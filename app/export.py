"""One article as Markdown or HTML, ready to paste into any other website or newsletter."""
import html
import json

from .shopify import body_html

def markdown(run):
    doc,approval=run['content'],run.get('approval')
    front={'title':doc['title'],'description':doc['description'],'slug':doc['slug'],'revision':run['revision'],'status':run['status'],
        'approved_by':approval['reviewer'] if approval else None,'approved_at':approval['at'] if approval else None}
    # JSON strings are valid YAML, so quotes and colons in a title cannot break the front matter.
    head='\n'.join(f'{key}: {json.dumps(value,ensure_ascii=False)}' for key,value in front.items())
    return f'---\n{head}\n---\n\n# {doc["title"]}\n\n{doc["description"]}\n\n'+'\n\n'.join(f'## {s["heading"]}\n\n{s["text"]}' for s in doc['sections'])+'\n'

def web_page(run):
    doc,e=run['content'],html.escape
    note='' if run.get('approval') else '<!-- Not approved: this revision has not passed editorial review. -->\n'
    return f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>{e(doc["title"])}</title>\n<meta name="description" content="{e(doc["description"])}">\n</head>\n<body>\n{note}<article>\n<h1>{e(doc["title"])}</h1>\n<p>{e(doc["description"])}</p>\n{body_html(doc)}\n</article>\n</body>\n</html>\n'

FORMATS={'markdown':(markdown,'text/markdown; charset=utf-8','md'),'html':(web_page,'text/html; charset=utf-8','html')}
