"""Open the locally hosted API Incident Investigator portfolio portal."""
import webbrowser
from threading import Timer
import uvicorn

if __name__ == '__main__':
    print('Opening http://127.0.0.1:8502 — synthetic demo only')
    Timer(1.5, lambda: webbrowser.open('http://127.0.0.1:8502')).start()
    uvicorn.run('web_portal:app', host='127.0.0.1', port=8502, reload=False)
