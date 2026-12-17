# Dual Database Setup & Deployment Guide: Local & Cloud MongoDB

The AI Study Assistant is built with a **Dual Database Architecture**, supporting:
1. **Local MongoDB** for offline, local development (via native MongoDB Community Server or Docker Compose).
2. **Cloud MongoDB** for production deployment (via MongoDB Atlas Free M0 Tier, Railway, AWS DocumentDB, etc.).

The system **automatically detects and switches** between local and cloud databases without requiring any manual switcher or extra `.env` files.

---

## 🏗️ Architecture Overview

```
                      STUDENT BROWSER
                            │
               ┌────────────┴────────────┐
               │                         │
               ▼                         ▼
   ┌───────────────────────┐ ┌───────────────────────┐
   │ Frontend (SPA)        │ │ Backend (FastAPI API) │
   │ Port 80 (Docker) /    │ │ Port 8000 (Python /   │
   │ Render Static Site    │ │  Render Web Service)  │
   └───────────────────────┘ └───────────┬───────────┘
                                         │
                         ┌───────────────┴───────────────┐
                         │                               │
               [Local MongoDB Online]         [Local MongoDB Offline /
                         │                       Cloud Deployment]
                         ▼                               ▼
               ┌───────────────────┐           ┌───────────────────┐
               │ Local MongoDB 7   │           │ MongoDB Atlas     │
               │ (.env.local)      │           │ (.env.cloud)      │
               │ localhost:27017   │           │ mongodb+srv://... │
               └───────────────────┘           └───────────────────┘
```

---

## 📁 Environment Files

### 1. Local MongoDB (`backend/.env.local`):
```env
GEMINI_API_KEY=your_gemini_key
GEMINI_MODEL=gemini-2.5-flash
JWT_SECRET=your_jwt_secret

MONGO_URI=mongodb://localhost:27017
MONGO_DB_NAME=study_assistant
```

### 2. Cloud MongoDB (`backend/.env.cloud`):
```env
GEMINI_API_KEY=your_gemini_key
GEMINI_MODEL=gemini-2.5-flash
JWT_SECRET=your_jwt_secret

MONGO_URI=mongodb+srv://<username>:<password>@<cluster>.mongodb.net/?retryWrites=true&w=majority
MONGO_DB_NAME=study_assistant
```

---

## 🛠️ Diagnostics & Connection Test Tool

The backend includes a dedicated CLI diagnostics tool to verify your MongoDB connection:

```bash
cd backend

# Auto-detects and tests active database:
python test_db.py

# Force test against Local MongoDB:
python test_db.py --local

# Force test against Cloud MongoDB:
python test_db.py --cloud

# Initialize and verify collection indexes:
python test_db.py --init
```

You can also check database status via the REST API at:
* `GET http://localhost:8000/api/db/status` - Live connection test, latency, collections, and mode.
* `GET http://localhost:8000/api/health` - Quick health status.

---

## 💻 Option 1: Running Local MongoDB

You have two simple ways to run local MongoDB:

### Method A: Docker Compose (Easiest - 1 Command)
A turnkey `mongo:7` container is included in `docker-compose.yml`.

To start only the local MongoDB container in the background:
```bash
docker compose up -d mongo
```
This starts MongoDB on `localhost:27017` with database `study_assistant` and persistent volume `mongo_data`.

To run the entire stack (MongoDB + Backend + Frontend) in Docker:
```bash
docker compose up -d --build
```

### Method B: Native MongoDB Community Server
If you already have MongoDB installed on your computer:
1. Ensure your `mongod` service is running on port `27017`.
2. In `backend/.env.local`, keep `MONGO_URI=mongodb://localhost:27017` and `MONGO_DB_NAME=study_assistant`.
3. Run `python test_db.py --init` to test and create indexes automatically.

---

## ☁️ Option 2: Cloud MongoDB (MongoDB Atlas Free Tier)

For cloud deployment (e.g. on Render, Docker Cloud, Railway, AWS), managed MongoDB Atlas ensures your study assistant's documents, users, and vector data persist permanently even when cloud compute instances restart.

### Setup MongoDB Atlas (Free M0 Cluster):
1. Sign up / log in at [mongodb.com/atlas](https://www.mongodb.com/atlas).
2. Create a free **M0** cluster.
3. Under **Database Access**, create a database user (username + password).
4. Under **Network Access**, allow access from anywhere (`0.0.0.0/0`) for cloud hosting.
5. Click **Connect -> Drivers** and copy your SRV connection string (`mongodb+srv://...`).
6. Put that URI in `backend/.env.cloud` as `MONGO_URI`.

### Running Cloud MongoDB via Docker Compose:
```bash
docker compose -f docker-compose.cloud.yml up -d --build
```

---

## 🚀 Deploying to Render (100% Free Tier)

Render automatically detects the cloud environment and connects to your external Cloud MongoDB.

### Step 1: Deploy Backend Web Service on Render

1. Log into your [Render Dashboard](https://dashboard.render.com/).
2. Click **New +** > **Web Service**.
3. Connect your GitHub repository.
4. Fill in settings:
   * **Name**: `study-assistant-backend`
   * **Root Directory**: `backend`
   * **Runtime**: `Python 3`
   * **Build Command**: `pip install -r requirements.txt`
   * **Start Command**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   * **Instance Type**: `Free`
5. Under **Environment Variables**, add:
   * `MONGO_URI`: Your MongoDB Atlas `mongodb+srv://...` connection string
   * `MONGO_DB_NAME`: `study_assistant`
   * `GEMINI_API_KEY`: Your Gemini API Key from [Google AI Studio](https://aistudio.google.com/app/apikey)
   * `GEMINI_MODEL`: `gemini-2.5-flash`
   * `JWT_SECRET`: Any secure random secret
   * `CHROMA_PERSIST_DIR`: `/tmp/chroma_db`
6. Click **Create Web Service**.

### Step 2: Deploy Frontend Static Site on Render

1. On Render Dashboard, click **New +** > **Static Site**.
2. Connect the same repository.
3. Configure settings:
   * **Name**: `study-assistant-frontend`
   * **Root Directory**: `frontend`
   * **Build Command**: `npm install && npm run build`
   * **Publish Directory**: `dist`
4. Under **Environment Variables**:
   * `VITE_API_URL`: `https://study-assistant-backend.onrender.com/api` *(your backend URL)*
5. Under **Redirects/Rewrites**:
   * Source: `/*` -> Destination: `/index.html` (Status: `Rewrite`)
6. Click **Create Static Site**.

---

## 1-Click Blueprint (`render.yaml`)

You can also deploy both Backend and Frontend together using the included [`render.yaml`](render.yaml) blueprint:
1. Go to Render Dashboard -> **Blueprints** -> **New Blueprint Instance**.
2. Select your repository.
3. Enter your Gemini API key and `MONGO_URI` when prompted.
