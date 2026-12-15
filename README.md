# VADAROD

Прототип банковского AI-помощника для поиска операций и документов, анализа движения средств и подготовки платёжных черновиков.

## Запуск

Требуются Python 3.11+, Node.js 20+ и npm.

Установка из корня проекта:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".\ai"
python -m pip install -e ".\backend[dev]"
cd frontend
npm install
```

Запуск Backend (из папки `backend`):

```powershell
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Запуск Frontend (из папки `frontend`):

```powershell
npm run dev
```

## Проверки

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
cd ..\ai
..\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm run build
```

Используются синтетические данные. Подписание и отправка платежей отключены.
