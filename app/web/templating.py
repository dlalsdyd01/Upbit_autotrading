from fastapi.templating import Jinja2Templates

from config.settings import PROJECT_ROOT

templates = Jinja2Templates(directory=str(PROJECT_ROOT / "app" / "web" / "templates"))
