import pyodbc, struct, os
from azure.identity import DefaultAzureCredential
SERVER = 'hqlvrmpwsgmu7npjvkn4wrrymm-pvccyk7bq2betjnwbhjob42ifu.datawarehouse.fabric.microsoft.com'
DB = 'lh_part_shortages_v2'
cred = DefaultAzureCredential()
tok = cred.get_token('https://database.windows.net/.default').token
exptoken = b''.join([bytes([b,0]) for b in tok.encode('utf-8')])
tokstruct = struct.pack('=i', len(exptoken)) + exptoken
SQL_COPT_SS_ACCESS_TOKEN = 1256
drv = '{ODBC Driver 18 for SQL Server}'
conn = pyodbc.connect(f'DRIVER={drv};SERVER={SERVER};DATABASE={DB};Encrypt=yes;', attrs_before={SQL_COPT_SS_ACCESS_TOKEN: tokstruct})
cur = conn.cursor()
cur.execute('SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA IN (\'ecc\',\'eng\',\'mdm\',\'quality\',\'scm\') ORDER BY TABLE_SCHEMA, TABLE_NAME')
rows = cur.fetchall()
print(f'Total tables: {len(rows)}')
for r in rows:
    cur2 = conn.cursor()
    cur2.execute(f'SELECT COUNT(*) FROM [{r[0]}].[{r[1]}]')
    cnt = cur2.fetchone()[0]
    print(f'  {r[0]:>10}.{r[1]:<32} {cnt:>9,} rows')
