import logging
import os
import smtplib
import ssl
from email.message import EmailMessage


RECIPIENT = "tempregex@gmail.com"
logger = logging.getLogger(__name__)


def main() -> None:
    username = os.environ.get("SMTP_USERNAME")
    password = os.environ.get("SMTP_PASSWORD")
    if not username or not password:
        raise RuntimeError("Set the SMTP_USERNAME and SMTP_PASSWORD Actions secrets to enable failure emails.")

    repository = os.environ.get("GITHUB_REPOSITORY", "unknown repository")
    run_id = os.environ.get("GITHUB_RUN_ID", "unknown")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    workflow = os.environ.get("GITHUB_WORKFLOW", "GitHub Actions workflow")
    job = os.environ.get("GITHUB_JOB", "unknown job")
    commit = os.environ.get("GITHUB_SHA", "unknown commit")
    run_url = f"https://github.com/{repository}/actions/runs/{run_id}/attempts/{run_attempt}"

    message = EmailMessage()
    message["Subject"] = f"GitHub Actions failure: {workflow}"
    message["From"] = username
    message["To"] = RECIPIENT
    message.set_content(
        f"Workflow: {workflow}\n"
        f"Job: {job}\n"
        f"Repository: {repository}\n"
        f"Commit: {commit}\n"
        f"Run: {run_url}\n"
    )

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.starttls(context=ssl.create_default_context())
        server.login(username, password)
        server.send_message(message)

    logger.info("Failure notification sent to %s for %s.", RECIPIENT, run_url)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    main()