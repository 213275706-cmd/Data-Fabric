"""Portable Office Open XML report with no embedded resources or macros."""
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZipFile,ZIP_DEFLATED
from execution.weave import COLUMNS

def document(job):
    plan=job['plan']
    result=job['result']
    def paragraph(value,size=21):
        return f'<w:p><w:r><w:rPr><w:sz w:val="{size}"/></w:rPr><w:t>{escape(str(value))}</w:t></w:r></w:p>'
    content=[paragraph(plan['algorithm'],36),paragraph(job['id']+' · v'+str(job['edition'])+' · '+job['updated_at']),
             paragraph(plan['recipe']),paragraph(result.get('note','')),paragraph('模拟研究场景。结果不代表实际风险或因果关系。')]
    for key,title in [('summary','汇总结果'),('forecast','未来七天'),('validation','时间顺序验证')]:
        if not result.get(key):continue
        content.append(paragraph(title,27))
        for row in result[key]:
            content.append(paragraph('  |  '.join(COLUMNS[k]+' '+str(v if v is not None else '—') for k,v in row.items())))
    content.extend([paragraph('数据血缘',27),paragraph(' → '.join(plan['steps'])),paragraph('、'.join(plan['fields']))])
    body='<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+''.join(content)+'</w:body></w:document>'
    out=BytesIO()
    with ZipFile(out,'w',ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml',body)
    return out.getvalue()
