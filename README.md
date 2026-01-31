# Interview Dojo - Python Version

Eine Vorstellungsgespräch-Trainings-App mit Google Gemini AI.

## Voraussetzungen

- Python 3.9 oder höher
- Google Gemini API Key

## Installation

1. **Öffne den `python_app` Ordner in Visual Studio Code**

2. **Erstelle eine virtuelle Umgebung (empfohlen):**
   ```bash
   python -m venv venv
   
   # Windows:
   venv\Scripts\activate
   
   # Mac/Linux:
   source venv/bin/activate
   ```

3. **Installiere die Abhängigkeiten:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Erstelle eine `.env` Datei mit deinem API-Schlüssel:**
   ```
   GEMINI_API_KEY=dein_api_schluessel_hier
   ```

## Starten

Führe das Programm aus:

```bash
python main.py
```

Oder mit uvicorn:

```bash
uvicorn main:app --reload --port 5000
```

Öffne dann **http://localhost:5000** in deinem Browser.

## Funktionen

- 🎯 Realistische Vorstellungsgespräch-Simulation
- 🇩🇪 Komplett auf Deutsch
- 👔 Strenger, professioneller Arbeitgeber (Big Boss)
- ⭐ Bewertung jeder Antwort (1-10 Punkte)
- 📊 Detaillierte Auswertung am Ende

## Projektstruktur

```
python_app/
├── main.py              # Haupt-Anwendung
├── requirements.txt     # Python-Abhängigkeiten
├── .env                 # API-Schlüssel (erstellen!)
├── templates/           # HTML-Templates
│   ├── setup.html
│   ├── interview.html
│   └── results.html
└── static/
    └── images/          # Bilder
        ├── boss_waiting.png
        ├── boss_speaking.png
        ├── th_koeln_logo.png
        └── office_background.png
```

## API-Schlüssel bekommen

1. Gehe zu https://aistudio.google.com/app/apikey
2. Erstelle einen neuen API-Schlüssel
3. Kopiere ihn in die `.env` Datei

## Lizenz

Erstellt für TH Köln Studenten.
