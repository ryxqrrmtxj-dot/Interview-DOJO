# Fixing "MURF_API_KEY nicht konfiguriert" Error

The error you're seeing is likely because:

1. **Server cache** - The Python server is still running old code
2. **Browser cache** - The browser has cached the old JavaScript/HTML files

## Solution:

### Step 1: Stop the Server
Kill the current FastAPI server process completely. In the terminal, press **Ctrl+C** multiple times if needed.

### Step 2: Clear Python Cache
```bash
Remove-Item -Path "./__pycache__" -Recurse -Force -ErrorAction SilentlyContinue
```

### Step 3: Restart the Server
```bash
uvicorn main:app --reload --port 5000
```

### Step 4: Clear Browser Cache
- **Chrome/Edge**: Press `Ctrl+Shift+Delete` → Select "Cached images and files" → Clear data
- **Firefox**: Press `Ctrl+Shift+Delete` → Select "Cache" → Clear Now

### Step 5: Hard Refresh in Browser
- Press `Ctrl+Shift+R` (or `Cmd+Shift+R` on Mac)

### Step 6: Test
Go to `http://localhost:5000` and start a new interview

---

## What Was Changed:

✅ **Removed all MURF references**  
✅ **Updated /speak endpoint** - Now uses Edge TTS instead  
✅ **Better error handling** - Clearer error messages  
✅ **Added tempfile support** - Better temp file management  

## If Error Persists:

Check the server logs to see what's actually happening:

```bash
curl -X POST http://localhost:5000/speak -H "Content-Type: application/json" -d '{"text":"Hallo"}'
```

This should return:
```json
{
  "audioUrl": "/audio/some-uuid",
  "success": true,
  "voice": "de-DE-ConradNeural"
}
```

If it returns an error with "MURF", the code wasn't reloaded properly.

---

## Server Status Endpoint:

Check that Edge TTS is installed:

```bash
curl http://localhost:5000/status
```

Should show: `"edge_tts_installed": true`
