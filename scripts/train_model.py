from pathlib import Path
import pandas as pd, json, joblib
from sklearn.pipeline import Pipeline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
ROOT=Path(__file__).resolve().parents[1]; train=ROOT/'datasets'/'documind_train.csv'
if not train.exists(): raise SystemExit(f'Missing required training dataset: {train}. Training was not run.')
df=pd.read_csv(train)
required={'text','label_document_type'}
if not required.issubset(df.columns): raise SystemExit(f'Missing columns: {required-set(df.columns)}')
df=df.dropna(subset=['text','label_document_type'])
if df.empty: raise SystemExit('No valid training rows.')
model=Pipeline([('tfidf',TfidfVectorizer(max_features=100000,ngram_range=(1,2),stop_words='english',sublinear_tf=True)),('classifier',LogisticRegression(max_iter=1500,class_weight='balanced'))])
model.fit(df.text.astype(str),df.label_document_type.astype(str))
out=ROOT/'backend'/'app'/'ml'/'artifacts'/'classifier.joblib'; out.parent.mkdir(parents=True,exist_ok=True); joblib.dump(model,out)
meta={'training_samples':len(df),'classes':model.classes_.tolist(),'artifact':str(out.relative_to(ROOT)),'trained_on':'documind_train.csv','test_dataset_used_for_training':False}
(ROOT/'reports'/'training_metadata.json').write_text(json.dumps(meta,indent=2)); print(json.dumps(meta,indent=2))
