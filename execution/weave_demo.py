"""Optional, read-only synthetic fixture evaluation. Never exposes a path or rows to the caller."""
import os
from pathlib import Path
import sqlite3
from platform_core.storage import DomainError
from execution.weave import EXTRA

def evaluate(case):
    root=Path(os.environ.get('MEDFABRIC_CITY_LAB',Path.home()/'Documents'/'ChatGPT'/'平台'/'city_lab'))
    if case not in ('original','fault','drift','rename'):raise DomainError('演练项目无效')
    source=root/'sources'/'air.sqlite'
    truth=root/'benchmark'/'air.sqlite'
    if not source.is_file() or not truth.is_file():raise DomainError('本机未配置模拟数据评测目录')
    db=sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        db.execute("ATTACH DATABASE ? AS benchmark",(truth.resolve().as_uri()+'?mode=ro',))
        db.execute("PRAGMA query_only=ON")
        if case=='rename':
            fields=[r[0] for r in db.execute('SELECT row_id,business_id,observed_at,district_id,pm25 AS concentration,unit FROM air LIMIT 0').description]
            return {'missing':list(set(EXTRA['air'].split())-set(fields))}
        scenario={'original':'pm25','fault':'CASE WHEN row_id%10=0 THEN NULL ELSE pm25 END',
            'drift':"CASE WHEN row_id%10=0 AND unit='ug/m3' THEN pm25+20 ELSE pm25 END"}[case]
        # The detection CTE uses only the observations. Reference data is joined after scoring.
        sql=f"""
        WITH obs AS (SELECT row_id,observed_at,district_id,unit,{scenario} AS value,
          row_number() OVER(PARTITION BY business_id ORDER BY row_id) AS seq FROM main.air),
        scored AS MATERIALIZED (SELECT *,
          value IS NULL OR value<0 OR seq>1 OR district_id NOT GLOB 'D00[1-8]' OR unit!='ug/m3' OR instr(observed_at,'/')>0 AS detected,
          CASE WHEN value>=0 AND seq=1 AND upper(district_id) GLOB 'D00[1-8]' THEN value*(CASE WHEN unit='mg/m3' THEN 1000 ELSE 1 END) END AS cleaned
          FROM obs),
        paired AS (SELECT s.*,t.pm25 AS expected,
          t.row_id IS NULL OR s.value IS NULL OR abs(s.value-t.pm25)>0.00001 OR s.district_id!=t.district_id OR s.observed_at!=t.observed_at AS bad
          FROM scored s LEFT JOIN benchmark.air t USING(row_id))
        SELECT count(*),sum(bad),sum(bad AND detected),sum(NOT bad AND detected),
         sum(bad AND cleaned IS NOT NULL AND abs(cleaned-expected)<0.00001 AND expected IS NOT NULL),
         sum(cleaned IS NOT NULL AND abs(cleaned-expected)>=0.00001),sum(cleaned IS NULL) FROM paired"""
        row=db.execute(sql).fetchone()
        return dict(zip(['total','bad','hit','false_positive','restored_pm','remaining_pm','excluded'],row))
    except sqlite3.Error:raise DomainError('评测副本结构不符合要求或正在更新') from None
    finally:db.close()
