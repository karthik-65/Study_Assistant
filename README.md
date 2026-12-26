# AI Study Assistant

An intelligent, full-stack **AI Study Assistant** built with **FastAPI**, **LangChain**, **Google Gemini**, **MongoDB**, **ChromaDB**, and **React (Vite)**. Upload study materials, hold document-grounded or open AI study conversations with cited page sources, listen to answers aloud, and generate timed MCQ quizzes directly from your notes.

---

## Features

- **Document RAG (Retrieval-Augmented Generation)**
  - Upload study materials (`.pdf`, `.txt`, `.md`) up to `25 MB` (configurable via `MAX_UPLOAD_MB`) with SHA-256 content deduplication and page-preserving `RecursiveCharacterTextSplitter` chunking.
  - Dense semantic retrieval using Google Gemini embeddings (`models/gemini-embedding-001`) with batched query embedding, automatic re-embedding on dimension mismatch, ChromaDB vector persistence, and MongoDB keyword fallback.
  - Multi-stage query routing (fast paths for greetings, document metadata, and parallel Map-Reduce summaries) plus hybrid confidence scoring and clickable page/chunk source citations.
- **Dual-Mode Chat & Continuity**
  - **Open Chat**: Persistent topic-titled conversations (`Your Chats`) for general study questions—only saved to the sidebar once a message is sent.
  - **Document Chat**: Document-scoped Q&A with active document header, multi-turn pronoun/context resolution, structured Markdown responses, and an explicit consent prompt before answering from general AI knowledge when content is not found in the document.
  - **Voice & Audio**: Browser Web Speech API microphone input and per-message Read Aloud playback with a clean mute/stop toggle.
- **Rich Markdown & Math Rendering**
  - Custom `MarkdownRenderer` supporting headings, nested lists, tables, copyable fenced code blocks, and inline/display LaTeX math rendered with KaTeX.
- **Interactive AI Quiz Generator**
  - Generates structured multiple-choice quizzes (MCQs) directly from uploaded documents via Gemini and Pydantic schemas.
  - Configurable question count, difficulty (`Easy`, `Medium`, `Hard`), centered countdown timer, confirmation modals, and detailed score breakdown with explanations.
- **Authentication, Isolation & Instant UI Hydration**
  - JWT authentication (`PyJWT`) with PBKDF2 password hashing and per-user data isolation in MongoDB (`users`, `documents`, `document_chunks`, `open_chats`, `messages`).
  - User-scoped `localStorage` caching for instant rendering of chats, sessions, and documents on load.
- **Modern Responsive UI**
  - Dark and Light themes, dedicated landing page for unauthenticated visitors, and smooth upload progress indicators.

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 19, Vite 8, KaTeX, Lucide React, Oxlint |
| **Backend** | FastAPI, Uvicorn, Pydantic, PyPDF, PyJWT |
| **AI & RAG** | LangChain (`langchain`, `langchain-core`, `langchain-text-splitters`, `langchain-google-genai`), Google Gemini (`gemini-2.5-flash`, `models/gemini-embedding-001`), ChromaDB |
| **Database** | MongoDB (`pymongo[srv]` — local MongoDB, Docker `mongo:7`, or MongoDB Atlas) |
| **Deployment** | Docker, Docker Compose, Nginx, Render Blueprint (`render.yaml`) |

---

## Environment Variables

Configure `backend/.env.local` for local development or `backend/.env.cloud` for cloud deployments (both are gitignored).

| Variable | Side | Default / Example | Description |
| :--- | :--- | :--- | :--- |
| `GEMINI_API_KEY` | Backend | — | Google Gemini API key (required for LLM & embeddings) |
| `GEMINI_MODEL` | Backend | `gemini-2.5-flash` | Gemini chat model |
| `GEMINI_EMBEDDING_MODEL` | Backend | `models/gemini-embedding-001` | Embedding model used for vector retrieval |
| `MONGO_URI` | Backend | `mongodb://localhost:27017` | Local MongoDB or MongoDB Atlas `mongodb+srv://` URI |
| `MONGO_DB_NAME` | Backend | `study_assistant` | Target MongoDB database name |
| `JWT_SECRET` | Backend | *(set a strong secret)* | Secret key for signing JWT auth tokens |
| `CHROMA_PERSIST_DIR` | Backend | `backend/chroma_db` | Directory for ChromaDB persistence (`/tmp/chroma_db` on Render) |
| `MAX_UPLOAD_MB` | Backend | `25` | Maximum uploaded file size in MB |
| `VITE_API_URL` | Frontend | `/api` (Vite proxy) | Backend API base URL for separate static hosting (e.g., Render) |

> `backend/app/db.py` automatically selects local or cloud MongoDB configuration based on deployment environment flags, `MONGO_URI`, and local port `27017` availability.

---

## Getting Started (Local Development)

### Prerequisites
- **Python 3.10+** (3.11 used in Docker & Render)
- **Node.js 18+** & npm
- **MongoDB** (local MongoDB Community Server, Docker `mongo:7`, or MongoDB Atlas)
- **Google Gemini API Key**

### 1. Backend Setup

```bash
cd backend

# Create and activate a virtual environment
python -m venv venv
# Windows:
venv\Scripts\activate
# Linux / macOS:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Test MongoDB connectivity and initialize collections/indexes
python test_db.py --init

# Optional: run offline RAG routing & chunking regression checks
python eval_rag.py

# Start the FastAPI server (http://localhost:8000)
python run.py
```

Interactive Swagger API documentation is available at `http://localhost:8000/docs`.

### 2. Frontend Setup

```bash
cd frontend

# Install dependencies
npm install

# Start the Vite dev server (http://localhost:5173)
npm run dev

# Lint and build checks
npm run lint
npm run build
```

---

## Docker & Render Deployment

```
                         STUDENT BROWSER
                                │
               ┌────────────────┴────────────────┐
               │                                 │
               ▼ (Render Cloud / Blueprint)      ▼ (Docker Compose)
     ┌───────────────────┐             ┌───────────────────┐
     │ Render Services   │             │ Docker Containers │
     │ - Backend Web Svc │             │ - Frontend Nginx  │
     │ - Frontend Static │             │ - FastAPI Backend │
     └─────────┬─────────┘             └─────────┬─────────┘
               │                                 │
               ▼                                 ▼
     ┌───────────────────┐             ┌───────────────────┐
     │ MongoDB Atlas     │             │ MongoDB (mongo:7) │
     │ (Cloud Cluster)   │             │                   │
     └───────────────────┘             └───────────────────┘
```

### Local Stack with Docker Compose (`mongo:7` + Backend + Frontend)
```bash
docker compose up -d --build
```
Open `http://localhost` in your browser.

### Cloud MongoDB Stack with Docker Compose (`backend/.env.cloud`)
```bash
docker compose -f docker-compose.cloud.yml up -d --build
```

### Render Deployment
A Render Blueprint is included in [`render.yaml`](render.yaml). For full step-by-step Render and Docker deployment instructions, see [`DEPLOYMENT.md`](DEPLOYMENT.md).

---

## API Overview

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/auth/register`, `/api/auth/login`, `/api/auth/me` | `POST` / `GET` | User registration, login, and profile verification |
| `/api/upload` | `POST` | Upload, hash-deduplicate, chunk, and embed documents |
| `/api/documents`, `/api/documents/{filename}` | `GET` / `DELETE` | List or delete uploaded documents |
| `/api/chunks` | `GET` | Inspect extracted chunks for a document |
| `/api/query` | `POST` | Query open chat or document-grounded RAG |
| `/api/history`, `/api/history/clear` | `GET` / `POST` | Load, save, or clear chat message history |
| `/api/open_chats`, `/api/open_chats/{session_id}` | `GET` / `POST` / `DELETE` | Manage open chat sessions |
| `/api/quiz/generate` | `POST` | Generate a structured MCQ quiz from a document |
| `/api/vector_store/rebuild` | `POST` | Rebuild ChromaDB vector index from MongoDB chunks |
| `/api/health`, `/api/db/status` | `GET` | Service health and MongoDB connection status |

---

## Project Structure

```
Study Assistant/
├── backend/
│   ├── app/
│   │   ├── auth.py              # JWT auth & PBKDF2 password hashing
│   │   ├── db.py                # MongoDB connection, auto-detection & CRUD
│   │   ├── main.py              # FastAPI app, auth, RAG, chat & quiz endpoints
│   │   ├── pdf_processor.py     # PDF/text extraction & RecursiveCharacterTextSplitter
│   │   └── rag_service.py       # Gemini embeddings, hybrid RAG, summaries & quiz gen
│   ├── .env.local               # Local environment variables (gitignored)
│   ├── .env.cloud               # Cloud environment variables (gitignored)
│   ├── Dockerfile               # Backend container image
│   ├── eval_rag.py              # Offline/live RAG regression check script
│   ├── requirements.txt         # Python dependencies
│   ├── run.py                   # Uvicorn development entry point
│   └── test_db.py               # MongoDB diagnostics & index initialization tool
├── frontend/
│   ├── public/
│   │   └── favicon.svg
│   ├── src/
│   │   ├── components/
│   │   │   ├── Auth/
│   │   │   │   └── AuthModal.jsx        # Login & registration modal
│   │   │   ├── Chat/
│   │   │   │   ├── ChatView.jsx         # Chat UI, voice input, read-aloud & citations
│   │   │   │   └── MarkdownRenderer.jsx # Markdown, code blocks & KaTeX renderer
│   │   │   ├── Documents/
│   │   │   │   └── DocumentSidebar.jsx  # Upload, search, preview & delete documents
│   │   │   ├── Landing/
│   │   │   │   └── LandingPage.jsx      # Unauthenticated welcome view
│   │   │   ├── Quiz/
│   │   │   │   └── QuizView.jsx         # Interactive MCQ quiz generator & reviewer
│   │   │   ├── Sidebar/
│   │   │   │   └── LeftSidebar.jsx      # Open chat sessions sidebar
│   │   │   └── Navbar.jsx               # Top bar, quiz switcher, theme & user menu
│   │   ├── services/
│   │   │   └── api.js                   # Backend REST API & auth client
│   │   ├── styles/
│   │   │   └── index.css                # Theme variables & component styles
│   │   ├── App.jsx                      # Workspace state, caching & view routing
│   │   └── main.jsx                     # React root
│   ├── Dockerfile                       # Multi-stage Vite + Nginx frontend image
│   ├── nginx.conf                       # Nginx SPA & proxy configuration
│   ├── package.json                     # Frontend scripts & dependencies
│   └── vite.config.js                   # Vite configuration
├── DEPLOYMENT.md
├── docker-compose.cloud.yml
├── docker-compose.yml
├── render.yaml
└── README.md
```
