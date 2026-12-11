# Using Azure for photos and data

I (Claude) cannot create resources in your Azure account. You create them once with the steps below
(about 10 minutes), paste two values into `.env`, and the app does the rest.

| What | Azure service | App setting |
|------|---------------|-------------|
| Property photos | Blob Storage | `STORAGE_BACKEND=azure` |
| Users, ads, clients (all data) | Azure Database for PostgreSQL | `DATABASE_URL=...` |

You can use either one alone, or both. Photos and data are independent.

## 0. Install the extra packages
```
python -m pip install -r requirements-azure.txt
```

## 1. Azure CLI + sign in
Install the Azure CLI (https://learn.microsoft.com/cli/azure/install-azure-cli), then:
```
az login
az group create --name ghariq-rg --location uaenorth
```
Pick a region near your users that your subscription allows (for example `uaenorth`, `centralindia`, `southeastasia`).
Use the same region for everything below.

## 2. Photos: Blob Storage
Storage account names must be 3-24 characters, lowercase letters and numbers only, and unique worldwide.
Replace `ghariqstore123` with your own.
```
az storage account create --name ghariqstore123 --resource-group ghariq-rg --location uaenorth --sku Standard_LRS --kind StorageV2 --allow-blob-public-access true --min-tls-version TLS1_2
az storage account show-connection-string --name ghariqstore123 --resource-group ghariq-rg --query connectionString -o tsv
```
Copy the long connection string it prints, then create the container (public READ for photos only, nobody can list or write):
```
az storage container create --name ghariq-images --public-access blob --connection-string "PASTE_CONNECTION_STRING_HERE"
```
In `.env`:
```
STORAGE_BACKEND=azure
AZURE_STORAGE_CONNECTION_STRING=PASTE_CONNECTION_STRING_HERE
AZURE_STORAGE_CONTAINER=ghariq-images
```
Never share or commit the connection string: it can write to your storage.

Photos already saved on your PC can be moved up (and deleted locally if you add `--delete-local`):
```
python -m flask --app app migrate-images
```

## 3. Data: PostgreSQL
Choose your own admin password (letters and numbers are easiest). Server names must be unique worldwide.
```
az postgres flexible-server create --resource-group ghariq-rg --name ghariq-db-123 --location uaenorth --admin-user ghariqadmin --admin-password "YourStrongPassword123" --sku-name Standard_B1ms --tier Burstable --storage-size 32 --public-access 0.0.0.0
az postgres flexible-server db create --resource-group ghariq-rg --server-name ghariq-db-123 --database-name ghariq
```
Flags change between CLI versions: if a command complains, run it with `--help`.
`--public-access 0.0.0.0` lets Azure services connect; to connect from your own PC also add your IP:
```
az postgres flexible-server firewall-rule create --resource-group ghariq-rg --name ghariq-db-123 --rule-name my-pc --start-ip-address YOUR.PUBLIC.IP --end-ip-address YOUR.PUBLIC.IP
```
(Find your IP at https://ifconfig.me. It changes on most home internet: re-add it if the connection stops working.)

In `.env`:
```
DATABASE_URL=postgresql+psycopg2://ghariqadmin:YourStrongPassword123@ghariq-db-123.postgres.database.azure.com:5432/ghariq?sslmode=require
```
On first start the app creates all tables itself. Then create your admin again, because this is a new empty database:
```
python -m flask --app app create-admin
```
Existing data in the old SQLite file is NOT copied automatically. If you need it moved, tell me and I will write a one-time copy script.

## 4. Check it
```
python check_setup.py
```
You want `[ OK ] Database connection works (postgresql)` and `[ OK ] Azure Blob container reachable`.

## Costs and safety
- Blob Storage and a Burstable PostgreSQL server are paid services (small at this size, but not free forever). Check the pricing page for your region and set a budget alert in Cost Management.
- To remove everything and stop charges: `az group delete --name ghariq-rg`
