import requests, json
from azure.identity import DefaultAzureCredential
cred = DefaultAzureCredential()
tok = cred.get_token('https://api.fabric.microsoft.com/.default').token
H = {'Authorization': f'Bearer {tok}'}
ws='2b2c447d-86e1-4982-a5b6-09d2e0f3482d'
r = requests.get(f'https://api.fabric.microsoft.com/v1/workspaces/{ws}/notebooks', headers=H, timeout=60)
for it in r.json().get('value', []):
    print(it['id'], it.get('displayName'))
