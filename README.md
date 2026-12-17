# AI Study Assistant 🎓🤖

An intelligent, interactive AI Study Assistant built with **FastAPI**, **LangChain**, **Google Gemini**, **MongoDB**, and **React (Vite)**.

---

## ✨ Features

- **📄 Document RAG (Retrieval-Augmented Generation)**:
  - Upload PDF study materials or notes.
  - Chunked text processing with LangChain recursive character text splitters.
  - Hybrid confidence scoring for precise source attribution and citations.
- **💬 Dual-Mode Chat & Continuity**:
  - Contextual conversation continuity with pronoun resolution.
  - Open AI chat sessions for general queries.
  - Document-grounded chat with explicit out-of-context consent checks.
  - Voice speech recognition and text-to-speech audio narration.
- **📝 AI Quiz Generator**:
  - Automatically generates multiple-choice quizzes (MCQs) directly from uploaded course materials.
  - Configurable question count, difficulty levels, timer, and detailed explanations.
- **🔒 Authentication & History**:
  - JWT authentication and PBKDF2 password hashing.
  - Multi-user isolation for documents, chat sessions, and history stored in MongoDB.
- **🎨 Modern Responsive UI**:
  - Clean glassmorphism design with Dark and Light mode support.
  - LaTeX math rendering with KaTeX.

---

## 🛠️ Tech Stack

- **Frontend**: React 19, Vite, KaTeX, Lucide React
- **Backend**: FastAPI, Uvicorn, LangChain, LangChain Google GenAI, PyPDF
- **Database**: MongoDB (users, documents, chat sessions, message history)
- **AI Model**: Google Gemini (`gemini-2.5-flash`)

---

## 🚀 Getting Started

### 1. Prerequisites
- Python 3.10+
- Node.js 18+ & npm
- MongoDB (local MongoDB Community Server, Docker `mongo:7`, or MongoDB Atlas)

---

### 2. Backend Setup

1. Navigate to the backend folder:
   ```bash
   cd backend
   ```

2. Create and activate a virtual environment (optional but recommended):
   ```bash
   python -m venv venv
   # Windows:
   venv\Scripts\activate
   # Linux/Mac:
   source venv/bin/activate
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Configure environment variables:
   - For **Local Development**: edit `backend/.env.local`
   - For **Cloud Deployment**: edit `backend/.env.cloud`

   The system **automatically detects and switches** between local and cloud databases without manual toggles.

5. Test database connection & initialize tables:
   ```bash
   python test_db.py --init
   ```

6. Start the backend server:
   ```bash
   python run.py
   ```
   The backend API will run at `http://localhost:8000` (API Docs at `http://localhost:8000/docs`).

---

### 3. Frontend Setup

1. Navigate to the frontend folder:
   ```bash
   cd frontend
   ```

2. Install dependencies:
   ```bash
   npm install
   ```

3. Start the Vite development server:
   ```bash
   npm run dev
   ```
   Open your browser at `http://localhost:5173`.

---

## 🐳 Docker & Render Deployment

Deploy the full stack with **Docker Compose** locally or on any VM, or host it for free on **Render**:

```
                         STUDENT BROWSER
                                │
               ┌────────────────┴────────────────┐
               │                                 │
               ▼ (Render Free Cloud)             ▼ (Docker Compose)
     ┌───────────────────┐             ┌───────────────────┐
     │ Render Services   │             │ Docker Containers │
     │ - Backend Web Svc │             │ - Frontend Nginx  │
     │ - Frontend Static │             │ - FastAPI Backend │
     └─────────┬─────────┘             └─────────┬─────────┘
               │                                 │
               ▼                                 ▼
     ┌───────────────────┐             ┌───────────────────┐
     │ MongoDB Atlas     │             │ MongoDB Database  │
     │ (Free Cloud Tier) │             │ (Port 27017)      │
     └───────────────────┘             └───────────────────┘
```

### Quick Run with Docker Compose:
1. Ensure your `backend/.env.local` is configured.
2. Build and launch containers:
   ```bash
   docker compose up -d --build
   ```
3. Access your application at `http://localhost`.

👉 **For complete step-by-step instructions on Render Free-Tier and Docker deployment, see [DEPLOYMENT.md](DEPLOYMENT.md).**

---

## 📂 Project Structure

```
Study Assistant/
├── backend/
│   ├── app/
│   │   ├── auth.py          # JWT authentication & password hashing
│   │   ├── db.py            # MongoDB database connection & CRUD operations
│   │   ├── main.py          # FastAPI application & endpoints
│   │   ├── pdf_processor.py # PDF extraction & document chunking
│   │   └── rag_service.py   # LangChain RAG & Gemini quiz generation
│   ├── requirements.txt     # Python backend dependencies
│   └── run.py               # Backend entry point
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── Auth/        # Login & registration modals
│   │   │   ├── Chat/        # Chat interface with KaTeX & speech tools
│   │   │   ├── Documents/   # Document upload & management sidebar
│   │   │   ├── Quiz/        # Interactive AI quiz generator & reviewer
│   │   │   ├── Sidebar/     # Left navigation & chat session manager
│   │   │   └── Navbar.jsx   # Top header navigation & theme toggler
│   │   ├── services/
│   │   │   └── api.js       # Backend API client
│   │   ├── styles/
│   │   │   └── index.css    # Core styling & design system
│   │   ├── App.jsx          # Main application component
│   │   └── main.jsx         # React root
│   ├── package.json
│   └── vite.config.js
├── .gitignore
└── README.md
```

---

## 📄 License
This project is open-source and available under the [MIT License](LICENSE).
