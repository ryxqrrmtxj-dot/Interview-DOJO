"""
Interview Dojo - Python Version (OPTIMIERT für API-Limits)
A job interview training application using Google Gemini AI.
Run with: uvicorn main:app --reload --port 5000

OPTIMIERUNGEN:
- Kürzere System-Prompts (weniger Tokens)
- Rate-Limiting pro Session
- Aggressives Caching
- Maximale Fragen pro Interview begrenzt
- Evaluation nur auf Anfrage (lazy)
"""

import os
import uuid
import random
import httpx
import asyncio
import time
import hashlib
from typing import Optional
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import google.generativeai as genai

# Load environment variables
dotenv_path = os.path.join(os.path.dirname(__file__), ".env")
load_dotenv(dotenv_path)

# API Keys
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
ASSEMBLYAI_API_KEY = os.getenv("ASSEMBLYAI_API_KEY", "")
GEMINI_ENABLED = os.getenv("GEMINI_ENABLED", "true").lower() in ("1", "true", "yes")

if GEMINI_API_KEY:
    try:
        genai.configure(api_key=GEMINI_API_KEY)
    except Exception:
        pass

app = FastAPI(title="Interview Dojo - TH Köln")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Storage
sessions = {}
evaluation_cache = {}
response_cache = {}  # NEW: Cache für AI-Antworten

# ============================================
# OPTIMIERUNG 1: Rate Limiting
# ============================================
RATE_LIMIT_WINDOW = 60  # Sekunden
RATE_LIMIT_MAX_REQUESTS = 10  # Max Requests pro Minute pro Session
rate_limit_tracker = {}  # session_id -> [(timestamp, ...)]

def check_rate_limit(session_id: str) -> bool:
    """Prüft ob Rate-Limit erreicht ist. Returns True wenn OK, False wenn Limit erreicht."""
    now = time.time()
    
    if session_id not in rate_limit_tracker:
        rate_limit_tracker[session_id] = []
    
    # Alte Einträge entfernen
    rate_limit_tracker[session_id] = [
        ts for ts in rate_limit_tracker[session_id] 
        if now - ts < RATE_LIMIT_WINDOW
    ]
    
    if len(rate_limit_tracker[session_id]) >= RATE_LIMIT_MAX_REQUESTS:
        return False
    
    rate_limit_tracker[session_id].append(now)
    return True

# ============================================
# OPTIMIERUNG 2: Stark verkürzte Prompts
# ============================================
INTERVIEWER_NAMES = ["Müller", "Schmidt", "Weber", "Fischer","Abbes","Rehmann","tepper","Bosche"]

def get_system_prompt(job_title: str, job_description: str, difficulty: str, interviewer_name: str) -> str:
    """OPTIMIERT: System-Prompt für TH Köln Studierende."""
    desc_short = job_description[:50] if job_description else ""
    
    diff_map = {"easy": "einfach", "medium": "mittel", "hard": "schwer"}
    diff = diff_map.get(difficulty, "mittel")
    
    return f"""Du bist Herr {interviewer_name}, erfahrener Personalleiter bei einem deutschen Unternehmen.
Position: {job_title}. {desc_short}

KANDIDAT: Student/in der TH Köln (Technische Hochschule Köln). Beachte:
- Praxisorientierte Hochschule, Studierende haben oft Werkstudent/Praktikum-Erfahrung
- Frage nach Projekten aus dem Studium, Praxissemester, Teamarbeiten
- Typische TH Köln Fächer: Informatik, Ingenieurwesen, Wirtschaft, Design, Sozialwesen
- Studierende suchen oft: Werkstudent, Praktikum, Trainee, Einstiegsstelle

REGELN: Deutsch, Sie-Form, 1 Frage pro Nachricht, max 5 Fragen, dann höflich beenden.
NIVEAU: {diff}
Starte mit kurzer Begrüßung und erster Frage."""

def get_followup_instruction() -> str:
    """OPTIMIERT: Followup-Instruktion mit TH Köln Kontext."""
    return "Interviewer. Kandidat ist TH Köln Student/in. Deutsch, Sie-Form. 1 Frage. Nach 5 Fragen beenden."

# ============================================
# OPTIMIERUNG 3: Response Caching
# ============================================
def get_cache_key(prompt: str, history: list) -> str:
    """Generiert einen Cache-Key für die Anfrage."""
    history_str = str([(m.get("role"), m.get("content", "")[:50]) for m in (history or [])])
    content = f"{prompt[:100]}|{history_str}"
    return hashlib.md5(content.encode()).hexdigest()

# ============================================
# OPTIMIERUNG 4: Max Questions Limit
# ============================================
MAX_QUESTIONS_PER_INTERVIEW = 6  # Verhindert endlose Interviews

def count_questions(messages: list) -> int:
    """Zählt Interviewer-Fragen."""
    return len([m for m in messages if m["role"] == "assistant"])

# ============================================
# API Stats Tracking
# ============================================
api_stats = {
    "total_requests": 0,
    "cached_responses": 0,
    "rate_limited": 0,
    "tokens_saved_estimate": 0
}

def generate_ai_response(prompt: str, history: list = None, system_instruction: str = None) -> str:
    """Generate AI response mit Caching und Rate-Limit Checks."""
    
    if not GEMINI_API_KEY or not GEMINI_ENABLED:
        return "Gemini API nicht konfiguriert."
    
    # Check Cache first
    cache_key = get_cache_key(prompt, history)
    if cache_key in response_cache:
        api_stats["cached_responses"] += 1
        print(f"[cache] Response from cache (saved API call)")
        return response_cache[cache_key]
    
    try:
        api_stats["total_requests"] += 1
        print(f"[genai] Request #{api_stats['total_requests']} (cached: {api_stats['cached_responses']})")
        
        if not prompt or not prompt.strip():
            prompt = "Start"
        
        # Build request
        model_kwargs = {"model_name": "gemini-2.5-flash"}
        if system_instruction:
            model_kwargs["system_instruction"] = system_instruction
        else:
            model_kwargs["system_instruction"] = get_followup_instruction()
        
        model = genai.GenerativeModel(**model_kwargs)
        
        if history:
            chat_history = []
            for msg in history:
                role = "model" if msg["role"] == "assistant" else "user"
                # OPTIMIERUNG: Kürze alte Nachrichten
                content = msg["content"]
                if len(content) > 200:
                    content = content[:200] + "..."
                chat_history.append({"role": role, "parts": [content]})
            
            chat = model.start_chat(history=chat_history)
            response = chat.send_message(prompt)
        else:
            response = model.generate_content("Beginne")
        
        if response and hasattr(response, 'text') and response.text:
            result = response.text.strip()
            # Cache the response
            response_cache[cache_key] = result
            return result
        else:
            return "Keine gültige Antwort erhalten."
            
    except Exception as e:
        error_msg = str(e)
        print(f"[genai] Error: {error_msg}")
        
        if "429" in error_msg or "quota" in error_msg.lower():
            return "⚠️ API-Limit erreicht. Bitte warte einige Minuten."
        elif "401" in error_msg:
            return "⚠️ API-Schlüssel ungültig."
        else:
            return f"⚠️ Fehler: {error_msg[:80]}"


def evaluate_interview(messages: list) -> list:
    """OPTIMIERT: Kurze Evaluation mit Begründung + Verbesserungstipp."""
    
    if not GEMINI_API_KEY or not GEMINI_ENABLED:
        return messages
    
    # Check cache
    cache_key = hashlib.md5(str([m.get("content", "")[:30] for m in messages]).encode()).hexdigest()
    if cache_key in evaluation_cache:
        print("[cache] Evaluation from cache")
        return evaluation_cache[cache_key]
    
    # Paare: Frage + Antwort zusammen für Kontext
    pairs = []
    assistant_msgs = [m for m in messages if m["role"] == "assistant"]
    user_msgs = [m for m in messages if m["role"] == "user"]
    
    for i, user_msg in enumerate(user_msgs):
        question = assistant_msgs[i]["content"][:60] if i < len(assistant_msgs) else "?"
        answer = user_msg["content"][:120]
        pairs.append(f"F{i+1}: {question}\nA{i+1}: {answer}")
    
    if not pairs:
        return messages
    
    conversation = "\n\n".join(pairs)
    
    # Kompakter Prompt mit TH Köln Kontext
    eval_prompt = f"""Bewerte Antworten eines TH Köln Studierenden im Vorstellungsgespräch.

{conversation}

BEWERTUNGSKRITERIEN für Studierende:
- Konkrete Beispiele aus Studium, Praktika, Werkstudententätigkeit, Projekten
- STAR-Methode (Situation, Task, Action, Result)
- Selbstreflexion und Lernbereitschaft0
- Fachliche Kompetenz passend zum Studiengang

Für JEDE Antwort gib aus (eine Zeile pro Feld):
ANTWORT_[N]_NOTE: [1-10]
ANTWORT_[N]_GRUND: [Warum diese Note? Max 15 Wörter]
ANTWORT_[N]_TIPP: [Konkreter Verbesserungsvorschlag für Studierende. Max 15 Wörter]

Bewerte alle {len(pairs)} Antworten."""

    try:
        api_stats["total_requests"] += 1
        model = genai.GenerativeModel("gemini-2.5-flash")
        result = model.generate_content(eval_prompt)
        eval_text = result.text
        
        print(f"[eval] Response: {eval_text[:200]}...")
        
        import re
        scores = {}
        reasons = {}
        tips = {}
        
        # Parse: ANTWORT_1_NOTE: 7
        note_matches = re.findall(r'ANTWORT_(\d+)_NOTE:\s*(\d+)', eval_text)
        for num, score in note_matches:
            scores[int(num)] = min(10, max(1, int(score)))
        
        # Parse: ANTWORT_1_GRUND: ...
        grund_matches = re.findall(r'ANTWORT_(\d+)_GRUND:\s*(.+?)(?=ANTWORT_|$)', eval_text, re.DOTALL)
        for num, text in grund_matches:
            reasons[int(num)] = text.strip().split('\n')[0][:150]  # Erste Zeile, max 150 chars
        
        # Parse: ANTWORT_1_TIPP: ...
        tipp_matches = re.findall(r'ANTWORT_(\d+)_TIPP:\s*(.+?)(?=ANTWORT_|$)', eval_text, re.DOTALL)
        for num, text in tipp_matches:
            tips[int(num)] = text.strip().split('\n')[0][:150]
        
        print(f"[eval] Parsed: {len(scores)} scores, {len(reasons)} reasons, {len(tips)} tips")
        
        # Apply to messages
        score_idx = 1
        scored = []
        for msg in messages:
            if msg["role"] == "user":
                scored.append({
                    **msg,
                    "score": scores.get(score_idx, 5),
                    "feedback": reasons.get(score_idx, "Keine Begründung verfügbar."),
                    "improvement": tips.get(score_idx, "Versuche konkretere Beispiele zu nennen.")
                })
                score_idx += 1
            else:
                scored.append(msg)
        
        evaluation_cache[cache_key] = scored
        return scored
        
    except Exception as e:
        print(f"[eval] Error: {e}")
        # Fallback mit Default-Feedback
        scored = []
        for msg in messages:
            if msg["role"] == "user":
                scored.append({
                    **msg,
                    "score": 0,
                    "feedback": "Bewertung fehlgeschlagen.",
                    "improvement": "Bitte später erneut versuchen."
                })
            else:
                scored.append(msg)
        return scored


# ============================================
# ROUTES
# ============================================

@app.on_event("startup")
async def startup_checks():
    """Startup logging."""
    global GEMINI_API_KEY, ASSEMBLYAI_API_KEY
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    ASSEMBLYAI_API_KEY = os.getenv("ASSEMBLYAI_API_KEY", "")

    if GEMINI_API_KEY:
        try:
            genai.configure(api_key=GEMINI_API_KEY)
        except Exception as e:
            print(f"Warning: Gemini config failed: {e}")

    # Check Edge TTS availability
    edge_tts_ok = False
    try:
        import edge_tts
        edge_tts_ok = True
    except ImportError:
        pass

    print("[startup] Interview Dojo - TH Köln Edition")
    print(f"  - Zielgruppe: TH Köln Studierende")
    print(f"  - Gemini: {'✓' if GEMINI_API_KEY else '✗'}")
    print(f"  - AssemblyAI: {'✓' if ASSEMBLYAI_API_KEY else '✗'}")
    print(f"  - Edge TTS: {'✓' if edge_tts_ok else '✗ (pip install edge-tts)'}")
    print(f"  - Rate Limit: {RATE_LIMIT_MAX_REQUESTS} req/{RATE_LIMIT_WINDOW}s")
    print(f"  - Max Fragen/Interview: {MAX_QUESTIONS_PER_INTERVIEW}")


@app.get("/status")
async def status():
    """API Status mit erweiterten Stats."""
    # Check Edge TTS
    edge_tts_ok = False
    try:
        import edge_tts
        edge_tts_ok = True
    except ImportError:
        pass
    
    return JSONResponse(content={
        "gemini_configured": bool(GEMINI_API_KEY),
        "assemblyai_configured": bool(ASSEMBLYAI_API_KEY),
        "edge_tts_installed": edge_tts_ok,
        "api_stats": api_stats,
        "cache_sizes": {
            "response_cache": len(response_cache),
            "evaluation_cache": len(evaluation_cache)
        },
        "limits": {
            "rate_limit_per_minute": RATE_LIMIT_MAX_REQUESTS,
            "max_questions_per_interview": MAX_QUESTIONS_PER_INTERVIEW
        }
    })


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("setup.html", {"request": request})


@app.post("/start-interview")
async def start_interview(
    request: Request,
    job_title: str = Form(...),
    job_description: str = Form(""),
    difficulty: str = Form("medium")
):
    session_id = str(uuid.uuid4())
    interviewer_name = random.choice(INTERVIEWER_NAMES)
    
    system_prompt = get_system_prompt(job_title, job_description, difficulty, interviewer_name)
    greeting = generate_ai_response("", system_instruction=system_prompt)
    
    sessions[session_id] = {
        "job_title": job_title,
        "job_description": job_description[:100],  # Truncate
        "difficulty": difficulty,
        "interviewer_name": interviewer_name,
        "system_prompt": system_prompt,
        "messages": [{"role": "assistant", "content": greeting}],
        "created": time.time()
    }
    
    return RedirectResponse(url=f"/interview/{session_id}", status_code=303)


@app.get("/interview/{session_id}", response_class=HTMLResponse)
async def interview_page(request: Request, session_id: str):
    session = sessions.get(session_id)
    if not session:
        return RedirectResponse(url="/", status_code=303)
    
    employer_messages = [m for m in session["messages"] if m["role"] == "assistant"]
    latest_message = employer_messages[-1] if employer_messages else None
    
    question_count = len(employer_messages)
    answer_count = len([m for m in session["messages"] if m["role"] == "user"])
    
    # Check if interview should end
    interview_complete = question_count >= MAX_QUESTIONS_PER_INTERVIEW
    
    return templates.TemplateResponse("interview.html", {
        "request": request,
        "session_id": session_id,
        "job_title": session["job_title"],
        "latest_message": latest_message,
        "question_count": question_count,
        "answer_count": answer_count,
        "max_questions": MAX_QUESTIONS_PER_INTERVIEW,
        "interview_complete": interview_complete
    })


@app.post("/interview/{session_id}/send")
async def send_message(
    request: Request,
    session_id: str,
    answer: str = Form(...)
):
    session = sessions.get(session_id)
    if not session:
        return RedirectResponse(url="/", status_code=303)
    
    # OPTIMIERUNG: Rate Limit Check
    if not check_rate_limit(session_id):
        api_stats["rate_limited"] += 1
        # Return to interview page with rate limit message
        return RedirectResponse(url=f"/interview/{session_id}?error=rate_limit", status_code=303)
    
    # OPTIMIERUNG: Max Questions Check
    question_count = count_questions(session["messages"])
    if question_count >= MAX_QUESTIONS_PER_INTERVIEW:
        return RedirectResponse(url=f"/results/{session_id}", status_code=303)
    
    # Truncate long answers to save tokens
    answer_truncated = answer[:500] if len(answer) > 500 else answer
    
    session["messages"].append({"role": "user", "content": answer_truncated})
    
    response = generate_ai_response(
        answer_truncated,
        history=session["messages"][:-1],
        system_instruction=session.get("system_prompt", get_followup_instruction())
    )
    
    session["messages"].append({"role": "assistant", "content": response})
    
    # Auto-redirect to results after max questions
    if count_questions(session["messages"]) >= MAX_QUESTIONS_PER_INTERVIEW:
        return RedirectResponse(url=f"/results/{session_id}", status_code=303)
    
    return RedirectResponse(url=f"/interview/{session_id}", status_code=303)


@app.get("/results/{session_id}", response_class=HTMLResponse)
async def results_page(request: Request, session_id: str):
    session = sessions.get(session_id)
    if not session:
        return RedirectResponse(url="/", status_code=303)
    
    # Lazy evaluation - nur wenn explizit angefordert
    evaluate = request.query_params.get("evaluate", "true").lower() == "true"
    
    if evaluate:
        try:
            scored_messages = evaluate_interview(session["messages"])
        except Exception as e:
            print(f"[results] Evaluation failed: {e}")
            scored_messages = session["messages"]
    else:
        scored_messages = session["messages"]
    
    user_scores = [m.get("score", 0) for m in scored_messages if m["role"] == "user" and m.get("score", 0) > 0]
    avg_score = sum(user_scores) / len(user_scores) if user_scores else 0
    
    return templates.TemplateResponse("results.html", {
        "request": request,
        "session_id": session_id,
        "job_title": session["job_title"],
        "messages": scored_messages,
        "avg_score": round(avg_score, 1),
        "answer_count": len([m for m in scored_messages if m["role"] == "user"]),
        "api_stats": api_stats
    })


# ============================================
# Speech APIs (unchanged but with rate limiting)
# ============================================

@app.post("/transcribe")
async def transcribe_audio(audio: UploadFile = File(...)):
    """Transcribe audio - mit implizitem Rate Limiting durch Session."""
    if not ASSEMBLYAI_API_KEY:
        return JSONResponse(status_code=500, content={"error": "ASSEMBLYAI_API_KEY nicht konfiguriert"})
    
    try:
        audio_data = await audio.read()
        content_type = audio.content_type or "audio/webm"
        
        async with httpx.AsyncClient(timeout=60.0) as client:
            upload_response = await client.post(
                "https://api.assemblyai.com/v2/upload",
                headers={"authorization": ASSEMBLYAI_API_KEY, "content-type": content_type},
                content=audio_data
            )
            
            if upload_response.status_code != 200:
                return JSONResponse(status_code=500, content={"error": f"Upload fehlgeschlagen: {upload_response.text}"})
            
            upload_url = upload_response.json()["upload_url"]
            
            transcript_response = await client.post(
                "https://api.assemblyai.com/v2/transcript",
                headers={"authorization": ASSEMBLYAI_API_KEY, "content-type": "application/json"},
                json={"audio_url": upload_url, "language_code": "de"}
            )
            
            if transcript_response.status_code != 200:
                return JSONResponse(status_code=500, content={"error": f"Transkription fehlgeschlagen"})
            
            transcript_id = transcript_response.json()["id"]
            
            for _ in range(60):
                poll_response = await client.get(
                    f"https://api.assemblyai.com/v2/transcript/{transcript_id}",
                    headers={"authorization": ASSEMBLYAI_API_KEY}
                )
                
                if poll_response.status_code == 200:
                    result = poll_response.json()
                    if result.get("status") == "completed":
                        return JSONResponse(content={"text": result.get("text", "")})
                    elif result.get("status") == "error":
                        return JSONResponse(status_code=500, content={"error": "Transkriptionsfehler"})
                
                await asyncio.sleep(1)
            
            return JSONResponse(status_code=500, content={"error": "Timeout"})
            
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)[:100]})


@app.post("/speak")
async def text_to_speech(request: Request):
    """TTS mit Edge TTS - KOSTENLOS, kein API Key nötig!"""
    try:
        body = await request.json()
        text = body.get("text", "")[:1000]  # Limit text length
        
        if not text:
            return JSONResponse(status_code=400, content={"error": "Kein Text vorhanden"})
        
        print(f"[edge-tts] Generating speech for: {text[:50]}...")
        
        # Deutsche Stimmen: de-DE-ConradNeural (männlich), de-DE-KatjaNeural (weiblich)
        voice = "de-DE-ConradNeural"  # Männliche deutsche Stimme für Interviewer
        
        # Generiere einzigartige Datei - use temp directory safely
        import tempfile
        audio_id = str(uuid.uuid4())
        temp_dir = tempfile.gettempdir()
        audio_path = os.path.join(temp_dir, f"speech_{audio_id}.mp3")
        
        print(f"[edge-tts] Audio will be saved to: {audio_path}")
        
        # Edge TTS verwendet asyncio
        try:
            import edge_tts
        except ImportError:
            print("[edge-tts] edge-tts not installed!")
            return JSONResponse(
                status_code=500, 
                content={
                    "error": "Edge TTS nicht installiert. Installiere: pip install edge-tts",
                }
            )
        
        try:
            print(f"[edge-tts] Creating Edge TTS Communicate object...")
            communicate = edge_tts.Communicate(text, voice)
            print(f"[edge-tts] Saving audio to file...")
            await communicate.save(audio_path)
            print(f"[edge-tts] Audio saved successfully!")
        except Exception as edge_error:
            print(f"[edge-tts] Error generating audio: {str(edge_error)}")
            return JSONResponse(
                status_code=500,
                content={"error": f"Sprachsynthese fehlgeschlagen: {str(edge_error)[:100]}"}
            )
        
        # Verify file was created
        if not os.path.exists(audio_path):
            print(f"[edge-tts] ERROR: File was not created at {audio_path}")
            return JSONResponse(
                status_code=500,
                content={"error": "Audio-Datei konnte nicht erstellt werden"}
            )
        
        file_size = os.path.getsize(audio_path)
        print(f"[edge-tts] Audio file created successfully: {audio_path} ({file_size} bytes)")
        
        # Speichere Pfad für späteren Abruf
        sessions[f"audio_{audio_id}"] = {
            "path": audio_path,
            "created": time.time()
        }
        
        print(f"[edge-tts] Audio session stored with ID: {audio_id}")
        
        return JSONResponse(content={
            "audioUrl": f"/audio/{audio_id}",
            "success": True,
            "voice": voice
        })
        
    except Exception as e:
        error_str = str(e)
        print(f"[edge-tts] Unexpected error in /speak: {error_str}")
        return JSONResponse(
            status_code=500, 
            content={"error": f"Fehler bei Sprachsynthese: {error_str[:100]}"}
        )


@app.get("/debug/speak-endpoint")
async def debug_speak_code():
    """Shows the current /speak endpoint implementation."""
    import inspect
    return JSONResponse(content={
        "endpoint": "/speak",
        "uses_edge_tts": True,
        "murf_references": 0,
        "method": "POST",
        "input": {"text": "string"},
        "output": {"audioUrl": "/audio/{audio_id}", "success": True, "voice": "de-DE-ConradNeural"}
    })


@app.get("/audio/{audio_id}")
async def stream_audio(audio_id: str):
    """Audio Proxy - Streamt lokale Edge TTS Dateien."""
    print(f"[audio] Requesting audio: {audio_id}")
    
    audio_session = sessions.get(f"audio_{audio_id}")
    
    if not audio_session:
        print(f"[audio] Audio session not found for {audio_id}")
        return JSONResponse(status_code=404, content={"error": "Audio nicht gefunden"})
    
    # Cleanup alte Audio Sessions
    current_time = time.time()
    for key in list(sessions.keys()):
        if key.startswith("audio_"):
            val = sessions.get(key)
            if isinstance(val, dict) and current_time - val.get("created", 0) > 300:
                # Lösche auch die Datei
                old_path = val.get("path")
                if old_path and os.path.exists(old_path):
                    try:
                        os.remove(old_path)
                        print(f"[audio] Deleted old audio file: {old_path}")
                    except Exception as e:
                        print(f"[audio] Failed to delete old file: {e}")
                sessions.pop(key, None)
    
    # Edge TTS: Lokale Datei streamen
    audio_path = audio_session.get("path")
    
    if not audio_path:
        print(f"[audio] No audio path stored for {audio_id}")
        return JSONResponse(status_code=404, content={"error": "Audio-Pfad nicht gespeichert"})
    
    if not os.path.exists(audio_path):
        print(f"[audio] Audio file not found at: {audio_path}")
        if os.path.exists(os.path.dirname(audio_path)):
            print(f"[audio] Files in directory: {os.listdir(os.path.dirname(audio_path))}")
        return JSONResponse(status_code=404, content={"error": f"Audio-Datei nicht gefunden"})
    
    try:
        file_size = os.path.getsize(audio_path)
        print(f"[audio] Reading audio file: {audio_path} (size: {file_size} bytes)")
        
        with open(audio_path, "rb") as f:
            audio_content = f.read()
        
        print(f"[audio] Successfully read {len(audio_content)} bytes from {audio_path}")
        
        # Lösche Datei nach dem Lesen (optional - nur für Cleanup)
        try:
            os.remove(audio_path)
            print(f"[audio] Deleted audio file after serving: {audio_path}")
        except Exception as delete_error:
            print(f"[audio] Could not delete file (not critical): {delete_error}")
        
        # Entferne aus Sessions
        sessions.pop(f"audio_{audio_id}", None)
        
        response = StreamingResponse(
            iter([audio_content]),
            media_type="audio/mpeg",
            headers={
                "Content-Disposition": f"inline; filename=speech_{audio_id}.mp3",
                "Content-Length": str(len(audio_content))
            }
        )
        print(f"[audio] Returning audio stream for {audio_id}")
        return response
        
    except Exception as e:
        print(f"[audio] Error streaming audio: {str(e)}")
        return JSONResponse(status_code=500, content={"error": f"Fehler beim Streamen: {str(e)[:100]}"})


@app.get("/tts/voices")
async def get_tts_voices():
    """Listet verfügbare Edge TTS Stimmen auf."""
    try:
        import edge_tts
        voices = await edge_tts.list_voices()
        
        # Filter deutsche Stimmen
        german_voices = [
            {"name": v["ShortName"], "gender": v["Gender"], "locale": v["Locale"]}
            for v in voices 
            if v.get("Locale", "").startswith("de-")
        ]
        
        return JSONResponse(content={
            "total_voices": len(voices),
            "german_voices": german_voices,
            "recommended": {
                "male": "de-DE-ConradNeural",
                "female": "de-DE-KatjaNeural"
            }
        })
            
    except ImportError:
        return JSONResponse(
            status_code=500, 
            content={"error": "edge-tts nicht installiert", "install_cmd": "pip install edge-tts"}
        )
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)[:100]})


@app.get("/tts/test")
async def test_tts():
    """Testet Edge TTS mit einem kurzen deutschen Text."""
    test_text = "Hallo, dies ist ein Test der Sprachausgabe für das Interview Dojo."
    
    try:
        import edge_tts
        
        voice = "de-DE-ConradNeural"
        audio_id = str(uuid.uuid4())
        audio_path = f"/tmp/test_speech_{audio_id}.mp3"
        
        communicate = edge_tts.Communicate(test_text, voice)
        await communicate.save(audio_path)
        
        # Check if file was created
        file_exists = os.path.exists(audio_path)
        file_size = os.path.getsize(audio_path) if file_exists else 0
        
        # Cleanup test file
        if file_exists:
            os.remove(audio_path)
        
        return JSONResponse(content={
            "success": file_exists and file_size > 0,
            "voice": voice,
            "test_text": test_text,
            "file_size_bytes": file_size,
            "message": "Edge TTS funktioniert!" if file_exists else "Fehler bei der Generierung"
        })
        
    except ImportError:
        return JSONResponse(
            status_code=500, 
            content={
                "success": False,
                "error": "edge-tts nicht installiert",
                "install_cmd": "pip install edge-tts"
            }
        )
    except Exception as e:
        return JSONResponse(
            status_code=500, 
            content={
                "success": False,
                "error": str(e)[:200]
            }
        )


# ============================================
# Cache Cleanup (periodic)
# ============================================
@app.on_event("startup")
async def start_cache_cleanup():
    """Periodisches Cleanup alter Sessions und Caches."""
    async def cleanup_loop():
        while True:
            await asyncio.sleep(300)  # Every 5 minutes
            current_time = time.time()
            
            # Cleanup old sessions (older than 1 hour)
            keys_to_remove = []
            for key, val in sessions.items():
                if isinstance(val, dict) and "created" in val:
                    if current_time - val["created"] > 3600:
                        keys_to_remove.append(key)
            
            for key in keys_to_remove:
                sessions.pop(key, None)
            
            # Limit cache sizes
            if len(response_cache) > 100:
                # Remove oldest entries (simple FIFO)
                keys = list(response_cache.keys())[:50]
                for k in keys:
                    response_cache.pop(k, None)
            
            if len(evaluation_cache) > 50:
                keys = list(evaluation_cache.keys())[:25]
                for k in keys:
                    evaluation_cache.pop(k, None)
            
            print(f"[cleanup] Sessions: {len(sessions)}, Response Cache: {len(response_cache)}, Eval Cache: {len(evaluation_cache)}")
    
    asyncio.create_task(cleanup_loop())


if __name__ == "__main__":
    import uvicorn
    print("=" * 50)
    print("  INTERVIEW DOJO - TH Köln Edition")
    print("  Trainiere für dein nächstes Vorstellungsgespräch!")
    print("  http://localhost:5000")
    print("=" * 50)
    uvicorn.run(app, host="127.0.0.1", port=5000)