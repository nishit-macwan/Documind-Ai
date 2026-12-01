import os, tempfile
os.environ['DATABASE_URL']='sqlite:///'+os.path.join(tempfile.gettempdir(),'documind_test.db')
os.environ['UPLOAD_DIR']=os.path.join(tempfile.gettempdir(),'documind_test_uploads')
from fastapi.testclient import TestClient
from app.main import app
client=TestClient(app)
def test_health():
    r=client.get('/health'); assert r.status_code==200 and r.json()['status']=='ok'
    assert client.get('/ready').status_code==200
    assert client.get('/docs').status_code==200
def test_registration_login_and_duplicate():
    email='test-documind@example.com'
    r=client.post('/api/v1/auth/register',json={'email':email,'password':'StrongPass123','full_name':'Test User'})
    assert r.status_code in (201,409)
    if r.status_code==201: assert r.json()['access_token']
    dup=client.post('/api/v1/auth/register',json={'email':email,'password':'StrongPass123','full_name':'Test User'})
    assert dup.status_code==409
    login=client.post('/api/v1/auth/login',data={'username':email,'password':'StrongPass123'})
    assert login.status_code==200
    assert client.get('/api/v1/auth/me',headers={'Authorization':'Bearer '+login.json()['access_token']}).status_code==200
def test_unauthorized_documents():
    assert client.get('/api/v1/documents').status_code==401

def _token(email):
    r=client.post('/api/v1/auth/register',json={'email':email,'password':'StrongPass123','full_name':'Upload Tester'})
    if r.status_code==201: return r.json()['access_token']
    return client.post('/api/v1/auth/login',data={'username':email,'password':'StrongPass123'}).json()['access_token']

def test_text_upload_search_and_owner_isolation():
    owner=_token('owner-upload@example.com'); other=_token('other-upload@example.com')
    headers={'Authorization':'Bearer '+owner}
    up=client.post('/api/v1/documents/upload',headers=headers,files=[('files',('research.txt',b'Title: A Practical Research Paper\nAbstract: This research paper studies retrieval systems and document search methods in depth.\nKeywords: retrieval, search\nIntroduction: The research paper presents findings.', 'text/plain'))])
    assert up.status_code==201,up.text
    doc=up.json()['items'][0]; assert doc['status']=='Completed'; assert doc['category'] in ('research_paper','unknown')
    assert client.get(f"/api/v1/documents/{doc['id']}",headers={'Authorization':'Bearer '+other}).status_code==404
    result=client.get('/api/v1/search',params={'q':'retrieval'},headers=headers)
    assert result.status_code==200 and result.json()['total']>=1
    assert client.get('/api/v1/dashboard/stats',headers={'Authorization':'Bearer '+other}).json()['total_documents']==0

def test_document_workflows_and_csv_export():
    token=_token('workflow@example.com'); headers={'Authorization':'Bearer '+token}
    invoice=("Invoice Number: INV-100\nInvoice Date: 2026-01-15\n"
             "Due Date: 2026-02-15\nSubtotal: 100.00\nTax: 18.00\n"
             "Total Amount: 118.00\n")
    receipt="Receipt Number: R-200\nAmount Paid: 118.00\nPayment Date: 2026-01-16\n"
    upload=client.post('/api/v1/documents/upload',headers=headers,files=[
        ('files',('invoice.txt',invoice.encode(),'text/plain')),
        ('files',('receipt.txt',receipt.encode(),'text/plain')),
    ])
    assert upload.status_code==201,upload.text
    docs=upload.json()['items']; assert len(docs)==2
    assert {d['status'] for d in docs}=={'Completed'}
    invoice_doc=next(d for d in docs if d['filename']=='invoice.txt')
    receipt_doc=next(d for d in docs if d['filename']=='receipt.txt')
    detail=client.get(f"/api/v1/documents/{invoice_doc['id']}",headers=headers)
    assert detail.status_code==200 and 'Invoice Number' in detail.json()['text']
    assert detail.json()['extracted_fields']['invoice_number']['value']=='INV-100'
    search=client.get('/api/v1/search',params={'q':'INV-100'},headers=headers)
    assert search.status_code==200 and search.json()['total']==1
    compare=client.post('/api/v1/ai/compare',headers=headers,json={'document_ids':[invoice_doc['id'],receipt_doc['id']]})
    assert compare.status_code==200
    assert any(row['field']=='invoice_number' for row in compare.json()['fields'])
    csv_response=client.get('/api/v1/exports/documents.csv',headers=headers)
    assert csv_response.status_code==200
    assert 'invoice.txt' in csv_response.text and 'text/csv' in csv_response.headers['content-type']
    other_headers={'Authorization':'Bearer '+_token('other-workflow@example.com')}
    assert client.get(f"/api/v1/documents/{invoice_doc['id']}",headers=other_headers).status_code==404
