# Nord Pool LT kainos

Statinis puslapis (GitHub Pages) su Lietuvos „Nord Pool“ kainomis.

- `index.html` – šiandien / rytoj (15 min)
- `istorija.html` – istorija nuo 2021-01-01 (para / savaitė / mėnuo / metai)
- `planavimas.html` – pigiausi laikai prietaisams + Home Assistant YAML

## Duomenys
`scripts/update_prices.py` ima kainas iš Elering API.
GitHub Action `.github/workflows/update-prices.yml` jį paleidžia automatiškai ir commit'ina:

- `prices.json` – vakar + šiandien + rytoj
- `data/history/YYYY.json` – visa istorija pagal metus

Pirmo paleidimo metu trūkstami metų failai atsisiunčiami patys.
Visą istoriją perkrauti: Actions → „Atnaujinti Nord Pool kainas“ → Run workflow → backfill.
