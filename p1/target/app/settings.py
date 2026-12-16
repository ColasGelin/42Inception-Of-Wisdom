import os


class Settings:
    def __init__(self):
        self.greeting = os.environ.get("GREETING", "Hello from the IoW target")


settings = Settings()
