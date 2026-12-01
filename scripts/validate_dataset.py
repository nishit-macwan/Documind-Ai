from pathlib import Path
import json
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
REQUIRED={'sample_id','text','label_document_type','expected_fields_json'}
summary={'files':{},'missing_files':[]}
for name in ['documind_train.csv','documind_test.csv']:
    path=ROOT/'datasets'/name
    if not path.exists(): summary['missing_files'].append(str(path)); continue
    df=pd.read_csv(path)
    missing=sorted(REQUIRED-set(df.columns))
    summary['files'][name]={'rows':len(df),'columns':list(df.columns),'missing_required_columns':missing,'missing_values':{c:int(df[c].isna().sum()) for c in df.columns},'duplicate_sample_ids':int(df['sample_id'].duplicated().sum()) if 'sample_id' in df else None,'class_distribution':df['label_document_type'].value_counts(dropna=False).to_dict() if 'label_document_type' in df else {}}
    if missing: raise SystemExit(f'{name} missing columns: {missing}')
(ROOT/'reports').mkdir(exist_ok=True)
(ROOT/'reports'/'dataset_validation.json').write_text(json.dumps(summary,indent=2))
print(json.dumps(summary,indent=2))
if summary['missing_files']: raise SystemExit('Dataset files are missing; no data was fabricated.')
