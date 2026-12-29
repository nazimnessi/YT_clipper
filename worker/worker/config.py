import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    WORKER_NAME = os.getenv("WORKER_NAME", "Clipper Worker")
    POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "5"))
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    DATA_DIR = os.getenv("DATA_DIR", "./data")


config = Config()