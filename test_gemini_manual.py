
from time import perf_counter

from app.config import GEMINI_MODEL
from app.extractor import get_gemini_client


def main():

    client = get_gemini_client()

    prompt = """
    You are a cooking assistant.

    List three dishes that can be prepared
    using rice, onions, and tomatoes.

    Return only the dish names.
    """

    print(f"Model: {GEMINI_MODEL}")
    print("Sending request to Gemini...")

    start_time = perf_counter()

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt
    )

    elapsed_time = perf_counter() - start_time

    print("\nGemini response:")
    print("-" * 50)
    print(response.text)

    print("\nPerformance metrics:")
    print("-" * 50)
    print(f"Latency: {elapsed_time:.3f} seconds")

    if response.usage_metadata is not None:

        usage = response.usage_metadata

        print(f"Input tokens: {usage.prompt_token_count}")

        print(f"Output tokens: {usage.candidates_token_count}")

        print(f"Total tokens: {usage.total_token_count}")

        print(
            f"Thinking tokens: "
            f"{getattr(usage, 'thoughts_token_count', None)}"
        )


if __name__ == "__main__":
    main()
