# AI Mail Router — PoC

Prosty PoC routera wiadomości. FastAPI przyjmuje zgłoszenie, agent AI
(`pydantic-ai` + lokalna Ollama z Bielikiem 3.2) wybiera dział i wysyła
wiadomość przez narzędzie `send_email`. Maile trafiają do MailHoga, a
nagłówek `Reply-To` jest ustawiany na adres nadawcy z requestu.

## Uruchomienie

Wymagania: Docker w wersji z Compose v2, ok. 8 GB pamięci i ok. 8 GB
miejsca na dysku.

```bash
docker compose up -d
```

Pierwszy start pobiera Bielika 3.2 Q4_K_M (ok. 6,7 GB) i tworzy alias
`bielik-router`. Pierwszy request może potrwać dłużej: model 11B ładuje się
do pamięci i na CPU działa wolniej.

- Swagger: <http://localhost:8000/api/v1/docs>
- MailHog: <http://localhost:8025>

## Test

```bash
curl -s -X POST http://localhost:8000/api/v1/route \
  -H 'Content-Type: application/json' \
  -d '{"email":"jan.nowak@example.com","message":"Nie działa mi komputer"}'
```

Przykładowa odpowiedź:

```json
{"recipient": "help-desk@example.com"}
```

W MailHogu powinna pojawić się wiadomość z:

- `To: help-desk@example.com`,
- `Reply-To: jan.nowak@example.com`,
- treścią oryginalnej wiadomości.

## Testy

Testy jednostkowe nie łączą się z Ollamą ani SMTP — mockują wysyłkę i agenta.

```bash
cd api
pip install -r requirements-dev.txt
python -m pytest -q
```

## API

`POST /api/v1/route`

```json
{
  "email": "jan.nowak@example.com",
  "message": "Chciałbym zgłosić urlop na jutro"
}
```

Dozwolone adresy docelowe (wymuszane przez typ `Literal` w narzędziu):
`human-resources@example.com`, `help-desk@example.com`, `it@example.com`,
`kadry@example.com`, `other@example.com`.

Kod: `api/app.py` (endpoint i modele), `api/agent.py` (prompt, agent i
narzędzie), `api/mailer.py` (SMTP). Konfiguracja jest czytana ze zmiennych
`OLLAMA_URL`, `OLLAMA_MODEL`, `SMTP_HOST`, `SMTP_PORT` i `MAIL_FROM`;
domyślne wartości pasują do usług w `docker-compose.yml`.

## Decyzje architektoniczne

- FastAPI + `pydantic-ai`. Agent ma jedno narzędzie `send_email(recipient)`
  i wywołuje je przez function calling; obsługę protokołu wykonuje Ollama.
- Odbiorcę wybiera model. Temat, treść i `Reply-To` buduje serwer, więc model
  nie ma kontroli nad nagłówkami wiadomości.
- Bielik 3.2 jest pobierany z oficjalnego GGUF na Hugging Face
  (`speakleash/Bielik-11B-v3.2-Instruct-GGUF:Q4_K_M`); w bibliotece Ollama
  nie ma tej wersji. Domyślny szablon Ollamy dla tego GGUF dokłada ok. 1000
  tokenów wytycznych, co znacząco wydłuża każdy request na CPU. Dlatego init
  tworzy alias `bielik-router` z krótkim szablonem ChatML z
  `ollama/bielik-router.modelfile` i wymusza go przez
  `OLLAMA_GO_TEMPLATE=1`.
- E-maile są wysyłane przez SMTP z biblioteki standardowej Pythona prosto do
  MailHoga.
- Poza zakresem PoC: autoryzacja API, retry, kolejka, baza danych i
  produkcyjna obsługa błędów modelu.

Ollama działa tu na CPU (na macOS Docker nie udostępnia GPU Apple).
