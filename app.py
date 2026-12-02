"""Entry point.

Local:   python app.py            (http://127.0.0.1:5001)
Render:  gunicorn app:app
"""

import os

from cafe import create_app

app = create_app()

if __name__ == "__main__":
    # Port 5001 so it doesn't clash with other Flask projects on the default 5000.
    app.run(debug=True, port=int(os.environ.get("PORT", 5001)))
