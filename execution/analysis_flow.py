"""Compose fixed operations over an authorized query delivery."""

import json
import math
from threading import BoundedSemaphore

from execution.analysis_ops import OPS, require
from execution.aggregate_worker import dispatch
from execution.dataset_quality_product import context_for, fields_for
from execution.delivery import digest
from management.catalog.grading import permit
from management.intake.ollama import IntakeLLM
from platform_core.resource_acl import plan_rights
from platform_core.storage import DomainError, new_id

SLOTS = BoundedSemaphore(2)
MODELS = {"predict", "classify", "pca", "cluster", "importance", "text_group"}


def validate(steps, columns):
    require(isinstance(steps, list) and 1 <= len(steps) <= 12, "请规划1至12个处理步骤")
    schemas = [list(columns)]
    for i, step in enumerate(steps, 1):
        require(
            isinstance(step, dict) and isinstance(step.get("op"), str) and step["op"] in OPS,
            f"第{i}步没有可执行的算子，请调整要求",
        )
        op = step["op"]
        label, low, high, _, output = OPS[op]
        parent = step.get("input")
        require(type(parent) is int and 0 <= parent < i, "每一步只能引用原结果或前面的步骤")
        if op in ("predict", "classify", "importance"):
            ancestor = parent
            while ancestor:
                prior = steps[ancestor - 1]
                require(
                    prior["op"] not in ("scale", "median", "cluster", "pca", "text_group", "outlier"),
                    "为避免测试集信息泄漏，请从全表拟合或填补前的步骤开始建模",
                )
                ancestor = prior["input"]
        available = schemas[parent]
        cols = step.get("fields")
        require(
            isinstance(cols, list)
            and low <= len(cols) <= high
            and all(isinstance(c, str) and c in available for c in cols)
            and len(set(cols)) == len(cols),
            f"第{i}步「{label}」字段不匹配，请检查输入及字段顺序",
        )
        allowed = {"op", "input", "fields"}
        if op == "optimize":
            allowed.add("budget")
            budget = step.get("budget")
            require(
                type(budget) in (float, int) and 0 <= budget <= 1e12 and math.isfinite(budget),
                "请提供非负预算",
            )
        require(not set(step) - allowed, "步骤包含未支持的参数")
        if op in ("group", "count"):
            schema = (cols[:-1] if op == "group" else cols) + output.split()[1:]
        elif op == "median":
            schema = available + [c + "_填补" for c in cols]
        elif output.startswith("+"):
            schema = available + output[1:].split()
        else:
            schema = output.split() or available
        require(len(set(schema)) == len(schema), f"第{i}步输出列重名")
        schemas.append(schema)
    return schemas


def authorize(runtime, principal, flow_id, delivery_id):
    require(isinstance(delivery_id, str) and delivery_id, "需要有效查询交付")
    ctx = context_for(runtime, flow_id, delivery_id, principal)
    if ctx.flow.get("created_by") != principal["id"]:
        raise DomainError("仅能处理自己的查询结果", 403)
    grade = permit(runtime, ctx.plan, "sandbox", principal)["level"]
    rights = plan_rights(runtime, principal, ctx.plan, "compute")
    if grade >= 3:
        raise DomainError("本次数据仅允许受控汇总，请使用科研沙箱中的授权方法", 403)
    require(
        len(ctx.result["rows"]) <= 10000
        and len(ctx.result["columns"]) <= 80
        and len(json.dumps(ctx.result, ensure_ascii=False).encode()) <= 8000000,
        "分析上限为一万行、80列和8 MB，请缩小查询范围",
    )
    return ctx, {k: v for k, v in OPS.items() if k not in MODELS or "model" in rights}


def propose(goal, fields, operations, provider):
    require(isinstance(goal, str) and 1 <= len(goal.strip()) <= 1200, "请描述要完成的分析")
    prompt = """你是数据工作流规划器。按用户目标逐项选择算子，生成完整的JSON计划，先列出全部子目标，再输出steps。
示例：如果要求先清洗空格，再分别统计类别并去重，输出
{"goals":["清洗空格","统计类别","去重"],"steps":[{"op":"trim","input":0,"fields":["city"]},{"op":"count","input":1,"fields":["city"]},{"op":"dedup","input":1,"fields":[]}]}。
input=0默认使用最近的预处理结果，没有预处理时使用原表，正整数引用已完成步骤序号，从1开始。只有必须跳过预处理使用原始数据时才设input=-1。分支使用共同的上游步骤。检查某一步的数据质量时，input必须指向被检查的那一步。统计汇总改变粒度，除非明确要求检查汇总表，否则质量检查应引用汇总前的表。
每步仅含op、input、fields，预算优化还需budget。只能使用给定列名和算子。质量检查和整行去重的fields为空。
不得遗漏条件或擅自填补，建模前避免数据泄漏。仅能处理已有交付范围。
无法完成时通过question说明缺失的字段或方法。"""
    catalog = {k: f'{v[0]}，{v[1]}至{v[2]}列，{v[3]}。输出：{v[4] or "原列"}' for k, v in operations.items()}
    payload = json.dumps({"算子": catalog, "输入字段": fields, "用户目标": goal}, ensure_ascii=False)
    client = IntakeLLM(provider=provider)
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": payload}]
    schema = {
        "type": "object",
        "properties": {
            "goals": {"type": "array", "items": {"type": "string"}},
            "steps": {
                "type": "array",
                "maxItems": 12,
                "items": {
                    "type": "object",
                    "properties": {
                        "op": {"type": "string", "enum": list(operations)},
                        "input": {"type": "integer", "minimum": -1},
                        "fields": {"type": "array", "items": {"type": "string"}},
                        "budget": {"type": "number"},
                    },
                    "required": ["op", "input", "fields"],
                    "additionalProperties": False,
                },
            },
            "question": {"type": "string"},
        },
        "required": ["goals", "steps"],
        "additionalProperties": False,
    }
    for attempt in range(2):
        answer = client.complete_json(
            messages, schema=schema, options={"temperature": 0, "num_predict": 1800, "num_ctx": 8192}
        )
        require(isinstance(answer, dict), "模型未返回有效计划")
        if answer.get("question"):
            raise DomainError(str(answer["question"])[:400])
        steps = answer.get("steps")
        try:
            if isinstance(steps, list):
                prepared = 0
                for index, item in enumerate(steps, 1):
                    if not isinstance(item, dict) or not isinstance(item.get("op"), str):
                        break
                    if item.get("input") == 0:
                        item["input"] = prepared
                    elif item.get("input") == -1:
                        item["input"] = 0
                    if item["op"] in ("dedup", "trim", "median", "fusion"):
                        prepared = index
            validate(steps, fields)
            require(all(step["op"] in operations for step in steps), "请仅选择已授权的方法")
            goals = answer.get("goals", [])
            require(isinstance(goals, list) and len(goals) <= len(steps), "缺少部分子任务")
            return steps
        except DomainError as exc:
            if attempt:
                raise
            messages.extend(
                [
                    {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)},
                    {
                        "role": "user",
                        "content": f"计划校验失败：{exc}。请逐项对照原始目标修正并返回完整JSON。",
                    },
                ]
            )


def handle(runtime, principal, flow_id, action, body):
    delivery_id = body.get("delivery_id")
    ctx, operations = authorize(runtime, principal, flow_id, delivery_id)
    metadata = fields_for(ctx)
    fields = {
        k: {key: v[key] for key in ("label", "type", "unit", "definition")} for k, v in metadata.items()
    }
    columns = ctx.result["columns"]
    if action == "options":
        return {
            "operations": operations,
            "fields": fields,
            "columns": columns,
            "rows": len(ctx.result["rows"]),
        }
    require(action in ("plan", "run", "export"), "未知分析操作")
    export = action == "export"
    if export:
        from execution.result_downloads import read_download

        read_download(runtime, flow_id, delivery_id, principal)
        run_id = body.get("run_id")
        require(isinstance(run_id, str), "请先执行方案")
        saved = runtime.execution.store.require("analysis_run", run_id)
        require(
            saved["delivery"] == delivery_id and saved["revision"] == body.get("revision"),
            "请使用已执行的方案",
        )
    steps = body.get("steps")
    if action == "plan" and steps is None:
        steps = propose(body.get("goal"), fields, operations, body.get("provider"))
    schemas = validate(steps, columns)
    if any(s["op"] not in operations for s in steps):
        raise DomainError("当前授权范围不包含该模型计算", 403)
    binding = digest(
        [
            flow_id,
            delivery_id,
            principal["id"],
            ctx.delivery["receipt"]["result_digest"],
            steps,
            fields,
            operations,
        ]
    )
    if action == "plan":
        return {"steps": steps, "schemas": schemas, "revision": binding}
    require(body.get("confirmed") is True and body.get("revision") == binding, "请重新核对并确认当前处理方案")
    if not SLOTS.acquire(blocking=False):
        raise DomainError("分析任务正在排队，请稍后重试", 429)
    try:
        records = dispatch(
            [
                "analysis",
                [],
                {
                    "result": {"columns": columns, "rows": ctx.result["rows"]},
                    "steps": steps,
                    "export": export,
                },
                0,
                None,
            ]
        )
    finally:
        SLOTS.release()
    latest, current = authorize(runtime, principal, flow_id, delivery_id)
    require(
        current == operations
        and latest.delivery["receipt"]["result_digest"] == ctx.delivery["receipt"]["result_digest"],
        "交付或权限已变化，请重新规划",
    )
    if export:
        read_download(runtime, flow_id, delivery_id, principal)
        runtime.execution.store.save(
            "analysis_export", new_id("EXPORT"), {"run": run_id}, 0, principal["id"], "导出分析工作簿"
        )
        return records
    run_id = new_id("ANALYSIS")
    runtime.execution.store.save(
        "analysis_run",
        run_id,
        {
            "delivery": delivery_id,
            "steps": steps,
            "revision": binding,
            "metrics": [{k: r[k] for k in ("rows", "ms")} for r in records],
        },
        0,
        principal["id"],
        "复杂分析完成",
    )
    return {"records": records, "id": run_id}
