from pathlib import Path
import json, joblib, pandas as pd
from sklearn.metrics import accuracy_score, precision_recall_fscore_support, classification_report, confusion_matrix
ROOT=Path(__file__).resolve().parents[1]; test=ROOT/'datasets'/'documind_test.csv'; art=ROOT/'backend/app/ml/artifacts/classifier.joblib'
if not test.exists(): raise SystemExit(f'Missing required test dataset: {test}. No metrics fabricated.')
if not art.exists(): raise SystemExit('Trained classifier missing. Run scripts/train_model.py first.')
df=pd.read_csv(test).dropna(subset=['text','label_document_type']); model=joblib.load(art); y=df.label_document_type.astype(str); pred=model.predict(df.text.astype(str))
p,r,f,_=precision_recall_fscore_support(y,pred,average='macro',zero_division=0)
metrics={'test_samples':len(df),'accuracy':float(accuracy_score(y,pred)),'macro_precision':float(p),'macro_recall':float(r),'macro_f1':float(f),'training_samples':None,'note':'Metrics reflect the supplied dataset only and do not establish production accuracy.'}
(ROOT/'reports').mkdir(exist_ok=True); (ROOT/'reports/model_metrics.json').write_text(json.dumps(metrics,indent=2)); (ROOT/'reports/classification_report.json').write_text(json.dumps(classification_report(y,pred,output_dict=True,zero_division=0),indent=2));
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
labels=sorted(set(y)|set(pred)); cm=confusion_matrix(y,pred,labels=labels); fig,ax=plt.subplots(figsize=(8,6)); im=ax.imshow(cm); ax.set_xticks(range(len(labels)),labels,rotation=45,ha='right'); ax.set_yticks(range(len(labels)),labels); ax.set_xlabel('Predicted'); ax.set_ylabel('Actual'); fig.colorbar(im); fig.tight_layout(); fig.savefig(ROOT/'reports/confusion_matrix.png',dpi=150); plt.close(fig)
print(json.dumps(metrics,indent=2))
