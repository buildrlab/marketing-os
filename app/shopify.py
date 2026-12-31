"""Send an approved article to a Shopify blog as a hidden draft. This module can never publish one."""
import html
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_VERSION='2026-10'
OWNER={'namespace':'marketingos','key':'content_id'}

FIND_BLOG='''query FindBlog($query: String!) {
  blogs(first: 5, query: $query) { nodes { id handle title } }
}'''
FIND_ARTICLE='''query FindArticle($query: String!) {
  articles(first: 5, query: $query) {
    nodes { id handle isPublished metafield(namespace: "marketingos", key: "content_id") { value } }
  }
}'''
READ_ARTICLE='''query ReadArticle($id: ID!) {
  article(id: $id) { id handle isPublished metafield(namespace: "marketingos", key: "content_id") { value } }
}'''
CREATE='''mutation CreateDraft($article: ArticleCreateInput!) {
  articleCreate(article: $article) {
    article { id handle isPublished }
    userErrors { field message }
  }
}'''
UPDATE='''mutation UpdateDraft($id: ID!, $article: ArticleUpdateInput!) {
  articleUpdate(id: $id, article: $article) {
    article { id handle isPublished }
    userErrors { field message }
  }
}'''

class ShopifyError(Exception):
    """Message is written for the person using the app and never contains a credential."""

def body_html(doc):
    """Article body only: Shopify's theme supplies the page title. Internal source names stay internal."""
    parts=[]
    for section in doc['sections']:
        parts.append(f'<h2>{html.escape(section["heading"])}</h2>')
        parts+=[f'<p>{html.escape(p.strip())}</p>' for p in re.split(r'\n\s*\n',section['text']) if p.strip()]
    return '\n'.join(parts)

def post(url,data,headers):
    with urlopen(Request(url,data=data,headers=headers),timeout=15) as response:
        return json.load(response)

class Shopify:
    def __init__(self,env=None,send=post):
        env=os.environ if env is None else env
        value=lambda name,default='':(env.get(name) or default).strip()
        self.store=value('SHOPIFY_STORE').lower().removeprefix('https://').rstrip('/')
        self.client_id,self.client_secret,self.token=value('SHOPIFY_CLIENT_ID'),value('SHOPIFY_CLIENT_SECRET'),value('SHOPIFY_ACCESS_TOKEN')
        self.blog,self.author=value('SHOPIFY_BLOG','news'),value('SHOPIFY_AUTHOR')
        self.send=send

    def problem(self):
        """What is missing from the settings, in words, or None when it is ready to use."""
        if not self.store:
            return 'Set SHOPIFY_STORE to connect a Shopify blog.'
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]*\.myshopify\.com',self.store):
            return 'SHOPIFY_STORE must be the store\'s myshopify.com address, for example my-store.myshopify.com.'
        if not self.token and not (self.client_id and self.client_secret):
            return 'Set SHOPIFY_CLIENT_ID and SHOPIFY_CLIENT_SECRET from your app in the Shopify Dev Dashboard.'
        if not re.fullmatch(r'[a-z0-9-]+',self.blog):
            return 'SHOPIFY_BLOG must be the blog\'s handle, for example news.'
        if not self.author:
            return 'Set SHOPIFY_AUTHOR to the name shown on the article.'
        return None

    def call(self,url,data,headers):
        try:
            return self.send(url,data,headers)
        except HTTPError as exc:
            if exc.code in (400,401,403):
                raise ShopifyError('Shopify refused the sign-in. Check the app\'s credentials, that it is installed on this store, and that it has read_content and write_content access.') from exc
            if exc.code==404:
                raise ShopifyError('Shopify does not recognise that store address. Check SHOPIFY_STORE.') from exc
            raise ShopifyError(f'Shopify could not take the request (HTTP {exc.code}). Wait a minute and try again.') from exc
        except (URLError,TimeoutError,ValueError,OSError) as exc:
            raise ShopifyError('No answer from Shopify. The draft may or may not have arrived. Try again: the same draft is reused, not copied.') from exc

    def sign_in(self):
        if self.token:
            return self.token
        answer=self.call(f'https://{self.store}/admin/oauth/access_token',urlencode({'grant_type':'client_credentials','client_id':self.client_id,'client_secret':self.client_secret}).encode(),{'Content-Type':'application/x-www-form-urlencoded'})
        token=answer.get('access_token') if isinstance(answer,dict) else None
        if not token:
            raise ShopifyError('Shopify did not return an access token. Check the client ID and secret.')
        return token

    def graphql(self,token,query,variables):
        answer=self.call(f'https://{self.store}/admin/api/{API_VERSION}/graphql.json',json.dumps({'query':query,'variables':variables}).encode(),{'Content-Type':'application/json','X-Shopify-Access-Token':token})
        if not isinstance(answer,dict) or answer.get('errors') or not isinstance(answer.get('data'),dict):
            errors=answer.get('errors') if isinstance(answer,dict) else None
            detail=errors[0].get('message','') if isinstance(errors,list) and errors and isinstance(errors[0],dict) else ''
            raise ShopifyError('Shopify rejected the request'+(f': {detail}' if detail else '.')+' The app needs read_content and write_content access.')
        return answer['data']

    def save_draft(self,run,known_id=None):
        """Create the hidden draft, or update the one made earlier. Refuses to touch anything else."""
        missing=self.problem()
        if missing:
            raise ShopifyError(missing)
        token,doc=self.sign_in(),run['content']
        blogs=self.graphql(token,FIND_BLOG,{'query':f'handle:{self.blog}'})['blogs']['nodes']
        blog=next((b for b in blogs if b['handle']==self.blog),None)
        if not blog:
            raise ShopifyError(f'No blog with the handle "{self.blog}" on this store. Check SHOPIFY_BLOG.')
        article=self.graphql(token,READ_ARTICLE,{'id':known_id}).get('article') if known_id else None
        if not article:
            number=blog['id'].rsplit('/',1)[-1]
            found=self.graphql(token,FIND_ARTICLE,{'query':f'blog_id:{number} AND handle:{doc["slug"]}'})['articles']['nodes']
            article=next((a for a in found if a['handle']==doc['slug']),None)
        fields={'title':doc['title'],'handle':doc['slug'],'body':body_html(doc),'summary':html.escape(doc['description']),'author':{'name':self.author},
            'metafields':[{**OWNER,'type':'single_line_text_field','value':run['id']},
                {'namespace':'global','key':'title_tag','type':'single_line_text_field','value':doc['title']},
                {'namespace':'global','key':'description_tag','type':'single_line_text_field','value':' '.join(doc['description'].split())}]}
        if article:
            if (article.get('metafield') or {}).get('value')!=run['id']:
                raise ShopifyError('Shopify already has a different article at this URL. Change the URL slug, approve the new revision and send it again.')
            if article['isPublished']:
                raise ShopifyError('This article is already live in Shopify, so it was left alone. Hide it there first, or make the change in Shopify.')
            answer=self.graphql(token,UPDATE,{'id':article['id'],'article':fields})['articleUpdate']
        else:
            answer=self.graphql(token,CREATE,{'article':{**fields,'blogId':blog['id'],'isPublished':False}})['articleCreate']
        if answer.get('userErrors') or not answer.get('article'):
            raise ShopifyError('Shopify did not accept the draft: '+(' '.join(e['message'] for e in answer.get('userErrors') or []) or 'no reason was given.'))
        saved=answer['article']
        return {'id':saved['id'],'handle':saved['handle'],'blog':blog['title'],'store':self.store,'updated_existing':bool(article),
            'admin_url':f'https://{self.store}/admin/articles/{saved["id"].rsplit("/",1)[-1]}'}
