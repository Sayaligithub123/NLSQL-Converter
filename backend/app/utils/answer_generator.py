import logging
from typing import List, Any

from google import genai
from google.genai import types

from app.config import settings

logger = logging.getLogger("nlsql.answer_generator")

_ANSWER_TEMPLATE = """
You are an assistant that turns raw SQL query results into a concise, user‑friendly answer.

User question: {question}
SQL query: {sql}
Result columns: {columns}
Result rows (show up to 10 rows):
{row_text}

Provide a short natural‑language answer that directly addresses the question, based on the data shown.
If the result set is empty, say "No matching records were found."
If the result set is large, you may summarise (e.g., "The query returned X rows.") but do not fabricate data.
"""

def _format_rows(columns: List[str], rows: List[List[Any]], max_rows: int = 10) -> str:
    """Return a text table representation limited to ``max_rows`` rows.
    """
    display_rows = rows[:max_rows]
    # Simple tab‑separated format
    header = "\t".join(columns)
    lines = [header]
    for r in display_rows:
        lines.append("\t".join([str(v) if v is not None else "NULL" for v in r]))
    if len(rows) > max_rows:
        lines.append(f"... ({len(rows) - max_rows} more rows omitted)")
    return "\n".join(lines)

def generate_answer(question: str, sql: str, columns: List[str], rows: List[List[Any]]) -> str:
    """Generate a natural‑language answer from the query results using Gemini.

    If Gemini is unavailable or fails, fall back to a deterministic short answer.
    """
    if not rows:
        return "No matching records were found."

    # Build a concise result snapshot.
    row_text = _format_rows(columns, rows)
    prompt = _ANSWER_TEMPLATE.format(
        question=question,
        sql=sql,
        columns=columns,
        row_text=row_text,
    )

    if not settings.GEMINI_API_KEY:
        logger.warning("GEMINI_API_KEY not set – using fallback answer.")
        return "(Answer generation requires Gemini API key.)"

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    candidate_models = [settings.GEMINI_MODEL, "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]
    seen = set()
    models = [m for m in candidate_models if m and not (m in seen or seen.add(m))]

    for model_name in models:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=[types.Content(role="user", parts=[types.Part(text=prompt)])],
                config=types.GenerateContentConfig(
                    temperature=0.2,
                    max_output_tokens=1024,
                ),
            )
            answer = response.text.strip()
            return answer
        except Exception as exc:
            logger.warning("Gemini [%s] answer generation failed: %s", model_name, exc)

    # Fallback deterministic answer if all models fail
    if len(rows) == 1 and len(columns) == 1:
        return f"The answer is {rows[0][0]}."
    return f"The query returned {len(rows)} rows."
