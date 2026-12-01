from pathlib import Path
import re, time, hashlib
from collections import Counter
from app.core.config import settings
from app.models.models import Document, DocumentChunk, ProcessingLog

ALLOWED = {'.pdf','.docx','.txt','.png','.jpg','.jpeg'}

def extract_document(path: Path, ext: str):
    pages=[]
    if ext == '.pdf':
        import fitz
        with fitz.open(path) as pdf:
            for i, page in enumerate(pdf):
                text = page.get_text('text').strip()
                if len(text) < 30:
                    try:
                        import pytesseract
                        from PIL import Image
                        import io
                        pix = page.get_pixmap(matrix=fitz.Matrix(2,2), alpha=False)
                        img = Image.open(io.BytesIO(pix.tobytes('png')))
                        text = (text+'\n'+pytesseract.image_to_string(img, lang=settings.ocr_language)).strip()
                    except Exception: pass
                pages.append((i+1,text))
    elif ext == '.docx':
        from docx import Document as Docx
        d=Docx(path); text='\n'.join(p.text for p in d.paragraphs)
        for table in d.tables:
            text += '\n'+'\n'.join(' | '.join(c.text for c in r.cells) for r in table.rows)
        pages=[(1,text)]
    elif ext == '.txt': pages=[(1,path.read_text(encoding='utf-8',errors='replace'))]
    else:
        import pytesseract
        from PIL import Image
        pages=[(1,pytesseract.image_to_string(Image.open(path), lang=settings.ocr_language))]
    return pages

def classify(text: str):
    # Deterministic baseline fallback; trained TF-IDF model is preferred when available.
    model_path=Path(__file__).resolve().parents[1]/'ml'/'artifacts'/'classifier.joblib'
    if model_path.exists():
        try:
            import joblib
            model=joblib.load(model_path); pred=model.predict([text])[0]
            probs=model.predict_proba([text])[0] if hasattr(model,'predict_proba') else []
            conf=float(max(probs)) if len(probs) else 0.5
            return (str(pred) if conf>=0.35 else 'unknown', conf)
        except Exception: pass
    t=text.lower()
    clues={
      'invoice':['invoice number','invoice no','bill to','subtotal','due date','tax amount'],
      'receipt':['receipt','amount paid','payment method','cashier','transaction id'],
      'purchase_order':['purchase order','po number','ship to','order quantity'],
      'bank_statement':['bank statement','opening balance','closing balance','withdrawal','deposit'],
      'research_paper':['abstract','references','keywords','methodology','doi'],
      'contract':['agreement','hereby','effective date','party of the first part','terms and conditions']}
    scores={k:sum(t.count(c) for c in v) for k,v in clues.items()}
    best=max(scores,key=scores.get) if scores else 'unknown'; n=scores[best]
    if n < 1: return 'unknown', 0.0
    return best, min(0.45+n*0.1,0.9)

def extract_fields(category: str, text: str):
    # Conservative regex extraction only; absent or ambiguous values remain null.
    fields={}
    patterns={
      'invoice': {'invoice_number':r'(?im)invoice\s*(?:number|no\.?|#)\s*[:#-]?\s*([A-Z0-9/-]+)','invoice_date':r'(?im)invoice date\s*[:#-]?\s*([\w,./ -]{6,24})','due_date':r'(?im)due date\s*[:#-]?\s*([\w,./ -]{6,24})','total_amount':r'(?im)(?:grand total|total amount|total)\s*[:$₹ ]*([\d,]+\.\d{2})','subtotal':r'(?im)subtotal\s*[:$₹ ]*([\d,]+\.\d{2})','tax':r'(?im)(?:tax|gst)\s*[:$₹ ]*([\d,]+\.\d{2})'},
      'receipt': {'receipt_number':r'(?im)receipt\s*(?:number|no\.?|#)\s*[:#-]?\s*([A-Z0-9/-]+)','amount_paid':r'(?im)(?:amount paid|total paid|total)\s*[:$₹ ]*([\d,]+\.\d{2})','payment_date':r'(?im)(?:payment date|date)\s*[:#-]?\s*([\w,./ -]{6,24})'},
      'purchase_order': {'order_number':r'(?im)(?:purchase order|po)\s*(?:number|no\.?|#)\s*[:#-]?\s*([A-Z0-9/-]+)','order_value':r'(?im)(?:order value|total)\s*[:$₹ ]*([\d,]+\.\d{2})'},
      'bank_statement': {'opening_balance':r'(?im)opening balance\s*[:$₹ ]*([\d,]+\.\d{2})','closing_balance':r'(?im)closing balance\s*[:$₹ ]*([\d,]+\.\d{2})'},
      'research_paper': {'title':r'(?im)^title\s*:\s*(.+)$','abstract':r'(?is)abstract\s*[:\n]+(.{40,1000}?)(?:\n\s*(?:keywords|introduction)\b|$)','keywords':r'(?im)keywords\s*[:：]\s*(.+)$','publication_year':r'\b(19\d{2}|20[0-2]\d)\b'},
      'contract': {'contract_number':r'(?im)(?:contract|agreement)\s*(?:number|no\.?|#)\s*[:#-]?\s*([A-Z0-9/-]+)','effective_date':r'(?im)effective date\s*[:#-]?\s*([\w,./ -]{6,24})','expiration_date':r'(?im)(?:expiration|expiry) date\s*[:#-]?\s*([\w,./ -]{6,24})','contract_value':r'(?im)(?:contract value|total value)\s*[:$₹ ]*([\d,]+\.\d{2})'} }
    for name,pat in patterns.get(category,{}).items():
        m=re.search(pat,text)
        fields[name]={'value':m.group(1).strip() if m else None,'confidence':0.75 if m else None,'source_page':None,'validation_status':'needs_review' if m else 'missing'}
    return fields

def process_document(db, doc: Document, path: Path):
    start=time.perf_counter(); doc.status='Processing'; db.commit()
    try:
        pages=extract_document(path, Path(doc.filename).suffix.lower())
        text='\n\n'.join(f'[Page {p}]\n{t}' for p,t in pages if t)
        if not text.strip(): raise ValueError('No text could be extracted. For scanned files, verify Tesseract OCR is installed.')
        category, confidence=classify(text)
        doc.extracted_text=text[:2_000_000]; doc.page_count=len(pages); doc.category=category; doc.confidence=confidence
        doc.extracted_fields=extract_fields(category,text)
        doc.chunks.clear()
        for idx in range(0,len(text),1200):
            chunk=text[idx:idx+1200]
            if chunk.strip():
                pm=re.search(r'\[Page (\d+)\]',chunk)
                doc.chunks.append(DocumentChunk(page_number=int(pm.group(1)) if pm else 1,chunk_index=idx//1200,text=chunk))
        doc.status='Completed'; doc.error_message=None
        db.add(ProcessingLog(document_id=doc.id,stage='pipeline',status='success',message='Extraction, classification, field parsing and indexing completed',duration_seconds=time.perf_counter()-start))
    except Exception as exc:
        doc.status='Failed'; doc.error_message=str(exc)[:500]
        db.add(ProcessingLog(document_id=doc.id,stage='pipeline',status='failed',message=type(exc).__name__,duration_seconds=time.perf_counter()-start))
    doc.processing_seconds=time.perf_counter()-start; db.commit(); db.refresh(doc)
    return doc
