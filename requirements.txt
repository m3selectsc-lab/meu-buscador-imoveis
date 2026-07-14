# M3 Select — Captação Inteligente · Deploy no Render (plano gratuito)

## Estrutura do projeto
```
/
├── app.py             # backend Flask (API + serve o frontend)
├── index.html         # frontend (servido pelo próprio Flask)
├── requirements.txt   # dependências
└── README-render.md
```
**Arquitetura de 1 serviço só:** o Flask serve o `index.html` na raiz (`/`)
e a API em `/api/buscar`. Mesma origem → sem bloqueio de CORS e apenas
uma instância gratuita. O Flask-CORS está ativo caso você queira hospedar
o frontend separado no futuro.

## Passo a passo no Render
1. Suba os 3 arquivos (`app.py`, `index.html`, `requirements.txt`) para um
   repositório no GitHub.
2. No painel do Render: **New → Web Service** → conecte o repositório.
3. Configure:
   - **Language/Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app --workers 1 --threads 4 --timeout 120`
   - **Instance Type:** Free
4. Deploy. A URL gerada (ex.: `https://m3-captacao.onrender.com`) já abre
   o sistema completo.

### Por que esses parâmetros do gunicorn
- `--workers 1`: a instância gratuita tem 512 MB de RAM — mais workers
  derrubam o serviço.
- `--threads 4`: permite atender o frontend enquanto o scraper espera
  resposta dos portais.
- `--timeout 120`: o scraper pode levar ~25s (2 portais × 12s de timeout);
  o padrão de 30s mataria o worker no meio da busca.

## Limitações que você PRECISA conhecer
1. **Cold start:** no plano gratuito o serviço hiberna após 15 min sem
   tráfego. A primeira busca do dia leva ~50s — o frontend avisa o
   corretor após 15s de espera. Para reduzir, configure um ping externo
   gratuito (ex.: UptimeRobot) no endpoint `/api/saude` a cada 10 min.
2. **Anti-bot dos portais:** OLX e Viva Real bloqueiam IPs de datacenter
   com frequência. Quando isso acontece, o sistema entra em modo
   ilustrativo — cards rotulados "DADOS ILUSTRATIVOS" cujos botões abrem
   a busca REAL do portal com os filtros aplicados. Nunca apresente um
   card ilustrativo a cliente como anúncio real.
3. **Termos de uso:** scraping viola os ToS dos portais. Para operação
   séria/escalada, o caminho é integração oficial via feed/CRM parceiro
   (o Grupo OLX oferece a imobiliárias anunciantes).
4. **Seletores mudam:** se o scraper parar de extrair, o ponto de ajuste
   são as funções `scrape_olx` e `scrape_vivareal` no `app.py` — a
   estratégia em camadas (JSON-LD → __NEXT_DATA__ → HTML) está comentada.

## Teste local
```
pip install -r requirements.txt
python app.py
# abra http://localhost:5000
```
