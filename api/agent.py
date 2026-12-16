import os
from dataclasses import dataclass
from typing import Literal

from pydantic import EmailStr
from pydantic_ai import Agent, RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from mailer import send_mail

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434")
MODEL = os.getenv("OLLAMA_MODEL", "bielik-router")

Department = Literal[
    "human-resources@example.com",
    "help-desk@example.com",
    "it@example.com",
    "kadry@example.com",
    "other@example.com",
]

DEPARTMENTS = {
    "human-resources@example.com": "rekrutacja, onboarding, benefity, HR po angielsku",
    "help-desk@example.com": "problemy użytkownika: komputer, konto, hasło, VPN",
    "it@example.com": "serwery, sieć, bezpieczeństwo, awarie usług",
    "kadry@example.com": "sprawy pracownicze po polsku: urlop, wynagrodzenie, zaświadczenie, umowa",
    "other@example.com": "sprawy niejasne lub niepasujące do żadnego działu",
}

SYSTEM_PROMPT = (
    "Jesteś routerem zgłoszeń. Twoim jedynym zadaniem jest wybrać dział i wywołać "
    "narzędzie send_email; nie odpowiadaj użytkownikowi tekstem.\n\n"
    "Działy:\n"
    + "\n".join(f"- {address}: {description}" for address, description in DEPARTMENTS.items())
    + "\n\n"
    "Zawsze wywołaj narzędzie send_email dokładnie raz. "
    "Wybierz recipient wyłącznie z listy działów. "
    "Wiadomości niejasne lub niezwiązane z pracą kieruj do other@example.com."
)


@dataclass
class MailContext:
    sender: EmailStr
    message: str
    recipient: str | None = None


model = OpenAIChatModel(
    MODEL,
    provider=OpenAIProvider(base_url=f"{OLLAMA_URL}/v1", api_key="ollama"),
)
agent = Agent(model, deps_type=MailContext, system_prompt=SYSTEM_PROMPT)


@agent.tool
async def send_email(ctx: RunContext[MailContext], recipient: Department) -> str:
    """Wyślij wiadomość e-mail do wybranego działu."""
    if ctx.deps.recipient:
        return "Wiadomość została już wysłana."

    send_mail(
        recipient=recipient,
        sender=str(ctx.deps.sender),
        message=ctx.deps.message,
    )
    ctx.deps.recipient = recipient
    return "Wysłano."


async def route_message(email: EmailStr, message: str) -> str | None:
    ctx = MailContext(sender=email, message=message)
    await agent.run(f"Nadawca: {email}\n\n{message}", deps=ctx)
    return ctx.recipient
