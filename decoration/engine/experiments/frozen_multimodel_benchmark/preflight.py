"""Read-only authenticated discovery for the explicitly selected providers."""
import sys
sys.dont_write_bytecode=True
from pathlib import Path
import argparse,json,requests
import providers as p

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    output=Path(args.output);output.mkdir(parents=True,exist_ok=True);rows=[]
    for profile in p.PROFILES.values():
        key,name=p.credential(profile)
        url={'gpt':'https://api.openai.com/v1/models','claude':'https://api.anthropic.com/v1/models','gemini':'https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000'}[profile['id']]
        headers={'Authorization':'Bearer '+key} if profile['id']=='gpt' else {'x-goog-api-key':key} if profile['id']=='gemini' else {'x-api-key':key,'anthropic-version':'2023-06-01'}
        row={'profile':profile['id'],'credential_env':name,'inference_calls':0}
        try:
            response=requests.get(url,headers=headers,timeout=40);row['http_status']=response.status_code
            data=response.json()
            if response.status_code==200:
                wanted={profile['reasoning_model'],profile['art_model']}
                found={r['name'].removeprefix('models/') for r in data.get('models',[])} if profile['id']=='gemini' else {r['id'] for r in data.get('data',[])}
                row.update(requested_models=sorted(wanted),available_models=sorted(wanted&found),all_requested_models_available=wanted<=found)
            else:row['error']=p.safe_error(data)
        except Exception as exc:row['error']=p.safe_error(exc)
        rows.append(row)
    result={'profiles':rows,'inference_calls':0,'ready':all(r.get('all_requested_models_available') for r in rows)}
    p.write(output/'provider_preflight.json',result);print(json.dumps(result),flush=True)
    if not result['ready']:raise SystemExit(1)

if __name__=='__main__':main()
