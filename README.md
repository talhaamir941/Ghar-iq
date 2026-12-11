# GharIQ - Property Portal

Stage 1: accounts, roles, dashboard, admin users page.
Stage 2: property ads - sellers post ads with photos, admins approve them.
Stage 3: public home page, browse, search, filters, sorting and pagination.
Stage 4: favourites, buyer-to-seller inquiries (seller inbox), report-ad with admin review.
Stage 5A: Agent Desk - property dealer role, private inventory (one-click publish to a public ad), clients, requirements, pipeline and follow-ups.
Bulk import: dealers upload an Excel/CSV sheet (plus a photo ZIP or pictures pasted in Excel) to add many properties or clients at once, with a preview first.
Stage 5B: Find Matches - type a requirement (English or Roman Urdu), get scored matches with reasons from the dealer's inventory, reverse matching (which clients a property suits), WhatsApp message draft.
AI price estimator: any signed-in user can estimate a sale price or monthly rent (sidebar > Price Estimator) using the trained model from the Home-price-predictor project.
Next: 5C (deals and ledger).

## Setup
```bash
python -m venv venv
venv\Scripts\activate            # Mac/Linux: source venv/bin/activate
python -m pip install -r requirements.txt
```
Edit `.env` and set a long random `SECRET_KEY`.

## Run
```bash
python app.py                    # http://127.0.0.1:5000
```
Optional auto-reload while developing: set `FLASK_DEBUG=1` first.

## Create an admin account
```bash
python -m flask --app app create-admin
```

## Reset a forgotten password (admin or any user)
```bash
python -m flask --app app reset-password
```

## Try the ad flow
1. Register a **seller** account (private window), open **Post an Ad**, fill the form, add photos.
2. Sign in as **admin**, open **Ad Approvals**, approve (or reject with a reason).
3. Open the ad page. Phone numbers are shown only to signed-in users.
4. Open **Browse properties** (no login needed) and try the filters, sorting and pages.
5. As a buyer: save an ad, send the seller a message, report an ad. Seller: check **Inbox**. Admin: check **Reported Ads**.

## Agent Desk (property dealers)
1. Register with **Work as a property dealer**. You land on the **Agent Desk**.
2. **Agent Profile**: set agency name, WhatsApp number and default commission.
3. **Inventory**: add properties with owner details (private to you). **Publish as public ad** creates a normal ad (admin approval still applies); owner details never go public.
4. **Clients**: add a client, add their requirement, then **Log an update** after every call (note, new status, next follow-up date). Today's follow-ups show on the Desk.

## Find Matches (Agent Desk > Find Matches)
Type what the client wants, e.g. `10 marla house DHA Lahore up to 5 crore, 4 bedrooms` or `Lahore mein 5 marla ka ghar, 2 crore tak`.
- City, property type and sale/rent must match. Budget, area, size and bedrooms are scored out of 100 and every score is explained.
- Slightly over budget shows as "Stretch"; if the owner's lowest price fits the budget it shows as "Negotiable".
- Save what was understood as a requirement on a client, or press **Find matches** on a saved requirement.
- A property page shows which clients it suits. The WhatsApp draft lists the top 3 and never includes owner details or the lowest price.

## Bulk import (Agent Desk > Bulk Import)
1. Download the Excel template (or use your own sheet; headings like Demand, Society, Contact are understood).
2. Photos: write the file names in the Photos column and upload a ZIP of the pictures, or paste the pictures into the Excel rows.
3. Upload, check the preview (problem rows and duplicates are listed), then confirm. Nothing is saved before you confirm.
Limits (config.py): 300 rows per file, 8 MB sheet, 35 MB ZIP, 600 photos per import. Pictures are saved as files in `static/uploads/` and linked to the property in the database.

## Background picture
The home page and the sign-in / register pages use `static/img/hero-home.svg`. To use your own photo instead, save it as `static/img/hero.jpg` (wide, about 1920x1080); it is picked up automatically and the dark fade keeps the text readable.

## Azure (photos in Blob Storage, data in PostgreSQL)
See `AZURE.md` for the setup steps. Install extras with `python -m pip install -r requirements-azure.txt`, then set `STORAGE_BACKEND=azure` and/or `DATABASE_URL` in `.env`.

## Photo storage (local or free online storage)
Photos are stored on this PC by default (`static/uploads/`). To use Cloudinary (free online storage with a CDN):
1. Create a free account at cloudinary.com (no card needed) and copy the Cloud name, API Key and API Secret from the dashboard.
2. Add to `.env`:  `STORAGE_BACKEND=cloudinary`, `CLOUDINARY_CLOUD_NAME=...`, `CLOUDINARY_API_KEY=...`, `CLOUDINARY_API_SECRET=...`
3. Restart the app. New photos now go online (checked and shrunk first); old local photos keep working.
4. To move old photos online: `python -m flask --app app migrate-images --delete-local`
Never share the API Secret or commit `.env`.

## AI price estimator (sidebar > Price Estimator)
Any signed-in user can estimate a sale price or a monthly rent. The model comes from https://github.com/aboutraza024/Home-price-predictor (OneHotEncoder + RandomForest on `FINAL_DATASET.csv`).
- The model file is `ml/home_price_model.pkl` (already trained and included). To retrain, e.g. after upgrading scikit-learn or changing the data: `python train_model.py` (about a minute).
- If the page says the model could not be opened, retrain with that command: a pickle saved by a different scikit-learn version may not load.
- **Islamabad only**: the training data has Islamabad listings (655 sectors and societies), so other cities cannot be estimated. The location box only accepts places the model knows.
- Types: House, Flat, Upper Portion, Lower Portion, Farm House. The model counts 1 marla = 225 sq ft (this differs from `MARLA_SQFT` above, which is not changed).
- Accuracy on held-out data: R2 about 0.94, typical error about PKR 7.5 million (larger on expensive sale prices). Treat the result as a guide, not a valuation.
- To use another model file, set `PRICE_MODEL_PATH` in `.env`; it must be a joblib file holding (pipeline, column names) with the columns `TYPE, AREA, PURPOSE, LOCATION, BUILD IN YEAR, BEDROOMS, BATHROOMS, PARKING SPACES`.
Files: `predictor.py`, `blueprints/estimator.py`, `templates/estimator/index.html`, `train_model.py`, `ml/`, `test_estimator.py`.

## Test
```bash
python -W ignore -m unittest -v
```

## Settings (config.py)
- `MARLA_SQFT` = 272.25 (use 225 if your region uses that; 1 kanal = 20 marla). Sizes are stored in sq ft for the AI model.
- `MAX_IMAGES_PER_AD` = 8, `MAX_IMAGE_MB` = 5

## Structure
- `app.py` app factory, filters, error pages, admin command
- `predictor.py` price model loader; `blueprints/estimator.py` the estimator page
- `matching.py` prompt understanding, scoring, WhatsApp draft
- `parsers.py` understands '4.5 crore', '10 marla', phone formats; `importer.py` reads and checks sheets
- `uploads.py` photo checks + storage (local or Cloudinary)
- `models.py` User, Property, PropertyImage; `forms.py`; `uploads.py` safe photo handling
- `blueprints/` agent, inventory, clients, bulk, match (Agent Desk), auth, main, admin, ads (seller), listings (public browse + detail), favourites, inquiries, reports
- `templates/`, `static/` pages, CSS, JS; photos go to `static/uploads/`
