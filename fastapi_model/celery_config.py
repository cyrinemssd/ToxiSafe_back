from celery import Celery

celery_app = Celery(
    "fastapi_app",
    broker="redis://localhost:6379/0",
    backend="redis://localhost:6379/0"
)

celery_app.conf.task_routes = {
    "tasks.answer_question_task": {"queue": "chatbot"},
    "tasks.scan_and_respond_task": {"queue": "scan"},
}
