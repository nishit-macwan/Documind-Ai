from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Form, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from sqlalchemy import or_, func
from pathlib import Path
from datetime import datetime
import hashlib, uuid, mimetypes, re, io, csv

from app.core.config import settings
from app.core.database import Base, engine, get_db
from app.core.security import hash_password, verify_password, create_access_token, get_current_user, admin_required
from app.models.models import User, Document, DocumentChunk, ProcessingLog, ActivityLog, ChatSession, ChatMessage
from app.services.processing import ALLOWED, process_document

Base.metadata.create_all(bind=engine)
app=FastAPI(title=settings.app_name, version='1.0.0', description='Intelligent document processing and analysis platform')
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, 'http://localhost:5173', 'http://127.0.0.1:5173'],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

def doc_dict(d):
    return {'id':d.id,'filename':d.filename,'content_type':d.content_type,'size_bytes':d.size_bytes,'status':d.status,'category':d.category,'confidence':d.confidence,'page_count':d.page_count,'processing_seconds':d.processing_seconds,'created_at':d.created_at.isoformat() if d.created_at else None,'error_message':d.error_message,'extracted_fields':d.extracted_fields or {}}

def owned_doc(db,user,doc_id):
    d=db.query(Document).filter(Document.id==doc_id,Document.owner_id==user.id).first()
    if not d: raise HTTPException(404,'Document not found')
    return d

@app.get('/health')
def health(): return {'status':'ok','app':settings.app_name}
@app.get('/ready')
def ready(db:Session=Depends(get_db)):
    try: db.execute(func.count().select() if False else __import__('sqlalchemy').text('SELECT 1')); return {'status':'ready','database':'connected'}
    except Exception: raise HTTPException(503,'Database unavailable')

@app.post('/api/v1/auth/register',status_code=201)
def register(payload:dict,db:Session=Depends(get_db)):
    email=str(payload.get('email','')).strip().lower(); password=str(payload.get('password','')); name=str(payload.get('full_name','')).strip()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email): raise HTTPException(422,'A valid email is required')
    if len(password)<8: raise HTTPException(422,'Password must contain at least 8 characters')
    if db.query(User).filter(User.email==email).first(): raise HTTPException(409,'Email already registered')
    u=User(email=email,full_name=name,password_hash=hash_password(password)); db.add(u); db.commit(); db.refresh(u)
    return {'access_token':create_access_token(u.id),'token_type':'bearer','user':{'id':u.id,'email':u.email,'full_name':u.full_name,'role':u.role}}
@app.post('/api/v1/auth/login')
def login(form:OAuth2PasswordRequestForm=Depends(),db:Session=Depends(get_db)):
    u=db.query(User).filter(User.email==form.username.lower()).first()
    if not u or not verify_password(form.password,u.password_hash): raise HTTPException(401,'Incorrect email or password')
    return {'access_token':create_access_token(u.id),'token_type':'bearer','user':{'id':u.id,'email':u.email,'full_name':u.full_name,'role':u.role}}
@app.get('/api/v1/auth/me')
def me(u:User=Depends(get_current_user)): return {'id':u.id,'email':u.email,'full_name':u.full_name,'role':u.role}
@app.patch('/api/v1/auth/me')
def update_me(payload:dict,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    if 'full_name' in payload: u.full_name=str(payload['full_name'])[:160]
    db.commit(); return {'id':u.id,'email':u.email,'full_name':u.full_name,'role':u.role}

@app.post('/api/v1/documents/upload',status_code=201)
async def upload(files:list[UploadFile]=File(...),u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    results=[]
    for f in files:
        filename=Path(f.filename or 'upload').name
        ext=Path(filename).suffix.lower()
        if ext not in ALLOWED: raise HTTPException(415,f'Unsupported file type: {ext or "unknown"}')
        data=await f.read(settings.max_upload_size_mb*1024*1024+1)
        if not data: raise HTTPException(422,'Empty file')
        if len(data)>settings.max_upload_size_mb*1024*1024: raise HTTPException(413,f'File exceeds {settings.max_upload_size_mb} MB limit')
        # Check magic bytes for formats where reliable signatures exist.
        if ext=='.pdf' and not data.startswith(b'%PDF-'): raise HTTPException(415,'File content does not match PDF extension')
        if ext in {'.jpg','.jpeg'} and not data.startswith(b'\xff\xd8\xff'): raise HTTPException(415,'File content does not match JPEG extension')
        if ext=='.png' and not data.startswith(b'\x89PNG\r\n\x1a\n'): raise HTTPException(415,'File content does not match PNG extension')
        sha=hashlib.sha256(data).hexdigest()
        duplicate=db.query(Document).filter(Document.owner_id==u.id,Document.sha256==sha).first()
        if duplicate: results.append({**doc_dict(duplicate),'duplicate':True}); continue
        stored=f'{uuid.uuid4().hex}{ext}'; path=Path(settings.upload_dir)/stored; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(data)
        d=Document(owner_id=u.id,filename=filename,stored_name=stored,content_type=f.content_type or mimetypes.guess_type(filename)[0] or 'application/octet-stream',size_bytes=len(data),sha256=sha,status='Queued')
        db.add(d); db.commit(); db.refresh(d)
        # Synchronous fallback keeps local demo runnable; production can enqueue this call in Celery.
        process_document(db,d,path)
        db.add(ActivityLog(owner_id=u.id,action='document_uploaded',entity_id=d.id)); db.commit()
        results.append(doc_dict(d))
    return {'items':results}
@app.get('/api/v1/documents')
def list_docs(q:str|None=None,category:str|None=None,status:str|None=None,page:int=Query(1,ge=1),page_size:int=Query(20,ge=1,le=100),u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    query=db.query(Document).filter(Document.owner_id==u.id)
    if q: query=query.filter(or_(Document.filename.ilike(f'%{q}%'),Document.extracted_text.ilike(f'%{q}%')))
    if category: query=query.filter(Document.category==category)
    if status: query=query.filter(Document.status==status)
    total=query.count(); items=query.order_by(Document.created_at.desc()).offset((page-1)*page_size).limit(page_size).all()
    return {'items':[doc_dict(d) for d in items],'total':total,'page':page,'page_size':page_size}
@app.get('/api/v1/documents/{document_id}')
def get_doc(document_id:int,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    d=owned_doc(db,u,document_id); return {**doc_dict(d),'text':d.extracted_text}
@app.delete('/api/v1/documents/{document_id}',status_code=204)
def delete_doc(document_id:int,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    d=owned_doc(db,u,document_id); path=Path(settings.upload_dir)/d.stored_name
    db.delete(d); db.commit()
    try: path.unlink(missing_ok=True)
    except OSError: pass
@app.post('/api/v1/documents/{document_id}/process')
def reprocess(document_id:int,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    d=owned_doc(db,u,document_id); return doc_dict(process_document(db,d,Path(settings.upload_dir)/d.stored_name))
@app.get('/api/v1/documents/{document_id}/status')
def status(document_id:int,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    d=owned_doc(db,u,document_id); return {'id':d.id,'status':d.status,'error_message':d.error_message}

@app.get('/api/v1/dashboard/stats')
def stats(u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    docs=db.query(Document).filter(Document.owner_id==u.id).all(); total=len(docs); done=sum(d.status=='Completed' for d in docs); failed=sum(d.status=='Failed' for d in docs)
    categories={}
    for d in docs: categories[d.category]=categories.get(d.category,0)+1
    recent=sorted(docs,key=lambda d:d.created_at or datetime.min,reverse=True)[:6]
    times=[d.processing_seconds for d in docs if d.status=='Completed']
    return {'total_documents':total,'completed_documents':done,'pending_documents':sum(d.status in ('Uploaded','Queued','Processing') for d in docs),'failed_documents':failed,'success_rate':round(done/total*100,1) if total else 0,'average_processing_seconds':round(sum(times)/len(times),3) if times else 0,'by_category':categories,'recent_uploads':[doc_dict(d) for d in recent]}

@app.get('/api/v1/search')
def search(q:str=Query(...,min_length=1),category:str|None=None,mode:str='keyword',page:int=1,page_size:int=20,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    docs=db.query(Document).filter(Document.owner_id==u.id)
    if category: docs=docs.filter(Document.category==category)
    ql=q.lower(); rows=docs.all()
    if mode=='semantic':
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.metrics.pairwise import cosine_similarity
            corpus=[d.extracted_text for d in rows]; vec=TfidfVectorizer(stop_words='english'); matrix=vec.fit_transform(corpus+[q]); sims=cosine_similarity(matrix[-1],matrix[:-1]).ravel()
            ranked=sorted(zip(rows,sims),key=lambda x:x[1],reverse=True); ranked=[(d,float(s)) for d,s in ranked if s>0]
        except Exception: ranked=[]
    else: ranked=[(d,1.0) for d in rows if ql in d.filename.lower() or ql in (d.extracted_text or '').lower()]
    total=len(ranked); result=[]
    for d,score in ranked[(page-1)*page_size:page*page_size]:
        text=d.extracted_text or ''; ix=text.lower().find(ql); snippet=(text[max(0,ix-80):ix+220] if ix>=0 else text[:220]).replace('\n',' ')
        result.append({**doc_dict(d),'score':round(score,4),'snippet':snippet})
    return {'items':result,'total':total,'page':page,'page_size':page_size,'mode':mode}

@app.post('/api/v1/ai/summarize')
def summarize(payload:dict,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    ids=payload.get('document_ids') or ([payload.get('document_id')] if payload.get('document_id') else [])
    if not ids: raise HTTPException(422,'Provide document_id or document_ids')
    docs=[owned_doc(db,u,int(i)) for i in ids]; text='\n'.join(d.extracted_text for d in docs)
    if not text.strip(): raise HTTPException(422,'Selected documents have no extracted text')
    sentences=re.split(r'(?<=[.!?])\s+',re.sub(r'\s+',' ',text)); keywords=sorted(set(re.findall(r'\b[A-Z][a-z]{3,}\b',text)))[:12]
    summary=' '.join(sentences[:3])[:1200]
    return {'provider':'extractive_fallback','label':'Extractive fallback (LLM not configured)','summary':summary,'key_points':[s for s in sentences[:8] if s.strip()],'named_entities':keywords,'important_amounts':re.findall(r'(?:₹|\$|€)\s?[\d,]+(?:\.\d{2})?',text)[:20],'important_dates':re.findall(r'\b(?:\d{1,2}[/-]){1,2}\d{2,4}\b',text)[:20],'action_items':[]}
@app.post('/api/v1/ai/chat')
def chat(payload:dict,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    question=str(payload.get('question','')).strip(); ids=payload.get('document_ids')
    if not question: raise HTTPException(422,'Question is required')
    query=db.query(Document).filter(Document.owner_id==u.id)
    if ids: query=query.filter(Document.id.in_([int(i) for i in ids]))
    docs=query.all(); chunks=[]
    terms=set(re.findall(r'\w+',question.lower()))
    for d in docs:
        for c in d.chunks:
            words=set(re.findall(r'\w+',c.text.lower())); score=len(terms & words)/(len(terms) or 1)
            if score>0: chunks.append((score,d,c))
    chunks.sort(key=lambda x:x[0],reverse=True); top=chunks[:5]
    if not top: answer='I could not find sufficient evidence in the selected documents to answer that question.'
    else: answer='LLM is not configured, so this is a retrieval-only response. Relevant passages:\n\n'+'\n\n'.join(f'[{d.filename}, page {c.page_number}] {c.text[:700]}' for _,d,c in top)
    return {'answer':answer,'provider':'retrieval_only_fallback','sources':[{'document_id':d.id,'filename':d.filename,'page':c.page_number,'snippet':c.text[:400]} for _,d,c in top]}
@app.post('/api/v1/ai/compare')
def compare(payload:dict,u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    ids=payload.get('document_ids',[])
    if len(ids)<2: raise HTTPException(422,'Select at least two documents')
    docs=[owned_doc(db,u,int(i)) for i in ids]; keys=set().union(*(d.extracted_fields.keys() for d in docs)); rows=[]
    for k in sorted(keys):
        vals=[(d.filename,(d.extracted_fields.get(k) or {}).get('value')) for d in docs]
        nonnull=[v for _,v in vals if v is not None]
        rows.append({'field':k,'values':[{'document':n,'value':v} for n,v in vals],'status':'missing_field' if len(nonnull)<len(vals) else ('match' if len(set(map(str,nonnull)))<=1 else 'different')})
    return {'documents':[{'id':d.id,'filename':d.filename} for d in docs],'fields':rows}

@app.get('/api/v1/exports/documents.csv')
def export_csv(u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    import pandas as pd
    docs=db.query(Document).filter(Document.owner_id==u.id).all()
    df=pd.DataFrame([{'id':d.id,'filename':d.filename,'category':d.category,'status':d.status,'confidence':d.confidence,'created_at':str(d.created_at)} for d in docs])
    from fastapi.responses import StreamingResponse
    stream=io.StringIO(); df.to_csv(stream,index=False); stream.seek(0)
    return StreamingResponse(iter([stream.getvalue()]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=documind-documents.csv'})
@app.get('/api/v1/admin/stats')
def admin_stats(u:User=Depends(admin_required),db:Session=Depends(get_db)):
    return {'users':db.query(User).count(),'documents':db.query(Document).count(),'failed_documents':db.query(Document).filter(Document.status=='Failed').count()}

@app.get('/api/v1/exports/documents.xlsx')
def export_excel(u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    import pandas as pd
    from fastapi.responses import StreamingResponse
    docs=db.query(Document).filter(Document.owner_id==u.id).all()
    rows=[]
    for d in docs:
        row={'id':d.id,'filename':d.filename,'category':d.category,'status':d.status,'confidence':d.confidence,'size_bytes':d.size_bytes,'created_at':str(d.created_at)}
        for k,v in (d.extracted_fields or {}).items(): row[k]=(v or {}).get('value')
        rows.append(row)
    buf=io.BytesIO()
    with pd.ExcelWriter(buf,engine='openpyxl') as writer: pd.DataFrame(rows).to_excel(writer,index=False,sheet_name='Documents')
    buf.seek(0)
    return StreamingResponse(buf,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename=documind-documents.xlsx'})

@app.get('/api/v1/exports/documents.pdf')
def export_pdf(u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from fastapi.responses import StreamingResponse
    docs=db.query(Document).filter(Document.owner_id==u.id).order_by(Document.created_at.desc()).all()
    buf=io.BytesIO(); styles=getSampleStyleSheet(); story=[Paragraph('DocuMind AI — Document Report',styles['Title']),Spacer(1,12),Paragraph(f'Generated {datetime.now().strftime("%Y-%m-%d %H:%M")}. {len(docs)} documents in your library.',styles['Normal']),Spacer(1,16)]
    data=[['Filename','Category','Status','Size (bytes)']]
    for d in docs: data.append([d.filename[:55],d.category,d.status,str(d.size_bytes)])
    table=Table(data,repeatRows=1,colWidths=[230,100,85,75]); table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#283653')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('GRID',(0,0),(-1,-1),.4,colors.HexColor('#ccd3df')),('FONTSIZE',(0,0),(-1,-1),8),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f4f6fa')])]))
    story.append(table); SimpleDocTemplate(buf,pagesize=A4,rightMargin=32,leftMargin=32,topMargin=36,bottomMargin=36).build(story); buf.seek(0)
    return StreamingResponse(buf,media_type='application/pdf',headers={'Content-Disposition':'attachment; filename=documind-report.pdf'})

@app.get('/api/v1/history')
def processing_history(page:int=Query(1,ge=1),page_size:int=Query(50,ge=1,le=100),u:User=Depends(get_current_user),db:Session=Depends(get_db)):
    query=db.query(ProcessingLog).join(Document,ProcessingLog.document_id==Document.id).filter(Document.owner_id==u.id)
    total=query.count(); rows=query.order_by(ProcessingLog.created_at.desc()).offset((page-1)*page_size).limit(page_size).all()
    return {'items':[{'id':x.id,'document_id':x.document_id,'stage':x.stage,'status':x.status,'message':x.message,'duration_seconds':x.duration_seconds,'created_at':x.created_at.isoformat() if x.created_at else None} for x in rows],'total':total,'page':page,'page_size':page_size}
