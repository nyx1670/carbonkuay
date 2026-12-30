# Carbon Litmus — running the demo

## First time

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python3 make_dummy_data.py              # factor sheet + controlled lists
python3 seed_demo_data.py               # accounts, products, recipes, 2026-10
python3 make_product_placeholders.py    # Carbon Link photo placeholders

streamlit run app.py
```

Every new terminal needs `source .venv/bin/activate` again. You'll know it
worked when the prompt starts with `(.venv)`.

## Accounts

| Username | Company | Country |
|---|---|---|
| `company-a` | Company A | Thailand |
| `company-b` | Company B | Thailand |
| `company-c` | Company C | Japan |

Password for all three: `demo-password-2026`

Sign in from **Sign in** at the right of the navbar.

## Demo path

1. **Carbon Link** — 12 listings across three suppliers in a card grid,
   ranked evidence-first. Pick a product from the dropdown to compare
   suppliers side by side; when the lowest-carbon figure has weaker evidence
   than a higher one, the page says so.

2. **Products** — register something new. Twelve product types are in the
   catalogue but unused: Frying Pans, Metal Pencil Cases, Wires, Hinges,
   Brackets, Pipes, Washers, Springs, Wrenches, Saucepans, Cable Trays,
   Sheet Metal. Pick materials from the dropdown, set kg per unit and kWh
   per unit, tick **List on Carbon Link**.

3. **Emission Calculation** — open period `2026-10` and fill the four tabs:
   - *Production* — good units of the new product
   - *Materials* — kg bought and kg left over. The tab tells you what the
     recipe needs and a typical 2–8% scrap range on top.
   - *Energy* — bump the metered totals to cover the new line
   - *Sales* — **pieces sold** per buyer, not percentages. The share is
     worked out for you underneath.

   Then **Save 2026-10**.

4. **Monthly Report** — six tabs. *Whole summary* has the headline numbers
   and the supplier PDF. *By product* shows each material, electricity and
   fuel with its share, shaded redder the bigger the share. *Buyer report
   preview* shows exactly what one buyer receives, with its own PDF.

5. **Carbon Link** again — the new product is now listed, as a card with a
   placeholder photo.

### Good moments to point at

- Two buyers, **Company X** and **Company Y**, have no account and still get
  reports — their supplier is on the platform, which is all that's needed.
- The buyer PDF contains no other buyer's name and not the supplier's site
  total. The supplier PDF shows everything, so it's the internal copy.
- Every report carries an audit hash over the inputs, factor versions,
  allocation policy and code version — never the results.

## Reset

```bash
python3 seed_demo_data.py --reset
python3 make_product_placeholders.py
```

The reset clears accounts and all entered data. Photos are left alone.

## Where data lives

| Path | What | Committed? |
|---|---|---|
| `data/users.json` | password hashes | no, gitignored |
| `data/workspace.json` | products, recipes, monthly data | no, gitignored |
| `Carbon_Emission_Data_Sheet.xlsx` | factors + controlled lists, read-only | yes |
| `assets/products/` | Carbon Link photos | yes |
| `.streamlit/config.toml` | **the dark theme** | yes |

`.streamlit/config.toml` is load-bearing: without it Streamlit renders in
its light theme and the page comes out white with unreadable text. The
leading dot hides the folder in Finder — check it survived with:

```bash
ls -la .streamlit
```

## Product photos

Three ways to get a photo onto a Carbon Link card, in order of convenience:

1. **Upload it in the app.** Products → Register a product has a photo
   field; Products → Edit a product can replace or remove one.
2. **Drop a file in** at `assets/products/<Product>_<Company>.png`:
   ```
   assets/products/Nuts_Company_A.png
   assets/products/Copper_Mallets_Company_C.png
   ```
3. **Generate placeholders** with `make_product_placeholders.py` — question
   mark tiles with the filename printed on them, so it's obvious which file
   to replace. It never overwrites an existing file, so re-running is safe.

Uploads are re-encoded: cropped square to 600 px and written as a fresh
PNG. That also strips camera metadata, **including GPS coordinates** — a
phone photo of a shop floor should not publish the factory's location on a
public listing.

Limits: 5 MB, PNG / JPG / WEBP.

## Tests

```bash
python3 -m pytest -q      # 222 tests
```

---

Every emission factor is a placeholder. Nothing produced here is a real
footprint, and no result may be called verified or certified — third-party
verification requires an accredited, independent body.
