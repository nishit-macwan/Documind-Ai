# DocuMind AI

## Start the localhost application

Requirements: Python 3.11+ and Node.js 20+ (Node.js includes npm).

If `node` or `npm` is not recognized, install the current Node.js LTS release from https://nodejs.org/, then reopen your terminal.

### Start automatically in VS Code

After the initial setup below, open this folder in VS Code and allow automatic workspace tasks when prompted. The backend and frontend start automatically whenever the workspace opens. Visit http://127.0.0.1:5173/ to use the app. These development servers are available only on your computer; they do not publish the app to the internet.

### 1. Create and activate the Python environment

From the project directory:

```bash
cd /Users/onlymec/Downloads/DocuMind-AI-source
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

If `.venv` already exists, only run:

```bash
source .venv/bin/activate
```

### 2. Start the backend

Open Terminal 1 and run:

```bash
cd /Users/onlymec/Downloads/DocuMind-AI-source/backend
PYTHONPATH=. ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. Start the frontend

Open Terminal 2 and run:

```bash
node --version
npm --version
cd /Users/onlymec/Downloads/DocuMind-AI-source/frontend
npm install
npm run dev -- --host 127.0.0.1
```

The `node --version` and `npm --version` commands should print version numbers. If either command fails, install Node.js and reopen the terminal before continuing.

### 4. Open the application

Open / in a browser.

Backend API docs: http://127.0.0.1:8000/docs

### Local login

Use this persistent local account:

- Email: `demo.user@documind.local`
- Password: `DocuMind@1234`

The account is stored in `backend/documind_dev.db` and will remain available when the server is restarted.

Press `Control-C` in both terminals to stop the application.
# Documind-Ai
