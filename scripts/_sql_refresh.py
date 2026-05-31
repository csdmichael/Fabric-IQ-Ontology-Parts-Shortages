import json, requests, time
from azure.identity import DefaultAzureCredential
ws = '2b2c447d-86e1-4982-a5b6-09d2e0f3482d'
ep = '12c47d8c-d0c6-4cae-8599-760f7c18b048'
cred = DefaultAzureCredential()
tok = cred.get_token('https://api.fabric.microsoft.com/.default').token
H = {'Authorization': f'Bearer {tok}', 'Content-Type':'application/json'}
url = f'https://api.fabric.microsoft.com/v1/workspaces/{ws}/sqlEndpoints/{ep}/refreshMetadata?preview=true'
r = requests.post(url, headers=H, json={'commands':[]})
print('refresh status', r.status_code, r.text[:400])
