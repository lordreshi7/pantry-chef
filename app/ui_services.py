"""Local service bindings. No network clients or index handles at import time."""
import logging
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from threading import Lock
from weakref import finalize

from app.retrieval import retrieve
from app.vector_store import ROOT, IndexUnavailable, open_index
from app.demo import DIGEST, Access, cloud


class LocalSearch:
    """One session's lazy, serialized reader of a disposable Chroma snapshot."""
    source = DIGEST

    def __init__(self):
        self.lock = Lock()
        self.sandbox = None
        self.index = None
        self._cleanup = None
        self.mode = None
        self.fallback = None

    def search(self, rows, query, timings):
        with self.lock:
            if self.index is None:
                if (not (ROOT / "chroma.sqlite3").is_file()
                        or any(p.is_symlink() or p.is_junction() for p in (ROOT, *ROOT.rglob("*")))):
                    raise IndexUnavailable("Local index unavailable")
                sandbox = TemporaryDirectory(prefix="chef-ui-", ignore_cleanup_errors=True)
                try:
                    path = copytree(ROOT, Path(sandbox.name), dirs_exist_ok=True)
                    index = open_index(self.source, path=path)
                except Exception:
                    self._release(None, sandbox)
                    raise
                self.sandbox, self.index = sandbox, index
                self._cleanup = finalize(self, self._release, index, sandbox)
            try:
                return self.index.search(rows, query, timings)
            except Exception:
                #The encoder also initializes lazily on the first query.
                self._discard()
                raise

    @staticmethod
    def _release(index, sandbox) -> None:
        if index is not None:
            try:
                index.close()
            except Exception:
                logging.getLogger(__name__).warning("Could not release the session Chroma client.")
        try:
            sandbox.cleanup()
            if not Path(sandbox.name).exists():
                return
        except OSError:
            pass
        logging.getLogger(__name__).warning("Temporary search files remain after cleanup.")

    def _discard(self) -> None:
        if self._cleanup is not None:
            self._cleanup()
        self.index = self.sandbox = self._cleanup = None

    def close(self) -> None:
        with self.lock:
            self._discard()

    def rank(self, *args, **kwargs):
        requested = kwargs.get("mode", "hybrid")
        if cloud():
            kwargs["mode"] = "structured"
        results = retrieve(*args, **kwargs, index=self)
        if cloud() and requested != "structured":
            results.fallback = "Structured portfolio demo"
        self.mode = results.mode
        self.fallback = bool(results.fallback)
        return results


class ConversationPort:
    """One turn, one lazy native client. Disabled mode lets ChefAgent fall back locally."""
    paid_provider = True

    def __init__(self, enabled, access=None):
        from app.gemini_adapter import GeminiAdapter
        self.adapter = GeminiAdapter(None, "gemini-3.8-flash")
        self.enabled = enabled
        self.access = access or Access()
        self.client = None
        self.attempts = 0
        self.failure = None

    def serialized_size(self, request):
        return self.adapter.serialized_size(request)

    async def generate(self, request, *, timeout_seconds):
        from app import config
        from app.agent import ModelError
        if not self.enabled or not self.access.allowed():
            self.failure = "disabled" if not self.enabled else "unauthorized"
            raise ModelError()
        if (not config.GEMINI_API_KEY
                or config.GEMINI_MODEL != "gemini-3.8-flash" or request.substitutions):
            self.failure = "unavailable"
            raise ModelError()
        if self.client is None:
            from google import genai
            from google.genai import types
            try:
                self.client = genai.Client(api_key=config.GEMINI_API_KEY, vertexai=False,
                    http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))
                from app.gemini_adapter import GeminiAdapter
                self.adapter = GeminiAdapter(self.client, config.GEMINI_MODEL)
            except Exception:
                self.failure = "unavailable"
                raise ModelError() from None
        if not self.access.reserve():
            self.failure = "budget_exhausted" if self.access.allowed() else "unauthorized"
            raise ModelError()
        self.attempts += 1
        self.failure = "provider_failure"
        reply = await self.adapter.generate(request, timeout_seconds=timeout_seconds)
        self.failure = None
        return reply

    async def close(self):
        if self.client is not None:
            try:
                await self.client.aio.aclose()
            finally:
                self.client.close()


class VariationDemo:
    """Fixed synthetic example. No user session, SQL, index or provider access."""
    def __init__(self):
        from contextlib import nullcontext
        from hashlib import sha256
        from app.schemas import UserProfile
        from app.session import ChefSession
        from app.tools import ToolDispatcher
        from evaluation.substitution_eval import cookbook, ROOT as project

        if sha256((project / "data/cookbooks/Sample Cookbook.pdf").read_bytes()).hexdigest() != DIGEST:
            raise ValueError("Unknown cookbook")
        row = cookbook()[19]

        class Sample:
            def list_stored_recipes(self, *, identity):
                return [row.model_copy(deep=True)] if identity == DIGEST else []

            def get_stored_by_source(self, identity, external_id):
                if identity == DIGEST and external_id == row.recipe.id:
                    return row.model_copy(deep=True)

        profile = UserProfile(pantry=[
            dict(name="whole wheat bread", quantity=2, unit="slice"),
            dict(name="avocado", quantity=1, unit="count"),
            dict(name="salt", quantity=1, unit="tsp"),
            dict(name="lime juice", quantity=1, unit="tbsp")])
        self.session = ChefSession(DIGEST, profile)
        self.tools = ToolDispatcher(self.session, lambda: nullcontext(Sample()), offline_substitutions=True)
        hit = self._check("search_recipes", mode="structured").candidates[0]
        pair = dict(reference_id=hit.reference_id, internal_id=hit.internal_id)
        found = self._check("find_substitutions", **pair)
        plan = next(p for p in found.review.plans if p.outcome == "eligible")
        self.proposal = self._check("validate_substitution", **pair, rule_ids=[d.rule_id for d in plan.decisions])
        if not self.proposal.proposal_id or self.proposal.review.plans[0] != plan:
            raise ValueError("Unverified plan")
        self.outcome = None

    def _check(self, name, **args):
        response = self.tools.dispatch(name, args)
        if not response.ok:
            raise ValueError("Demo unavailable")
        return response.data

    def decide(self, accept):
        key = self.proposal.proposal_id
        if accept:
            self.tools.confirm_variation(key, 0)
        else:
            self.session.reject_variation(key, 0)
        self.outcome = "Confirmed" if accept else "Rejected"
