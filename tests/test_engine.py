import asyncio
import sqlite3
from datetime import timedelta

from app.api.client import AbuseIPDBClient
from app.api.demo import DemoClient
from app.core.models import CheckStatus
from app.core.timeutil import utc_now
from app.database.repository import Repository, SessionStatus
from app.services.checker import CheckEngine, EngineConfig
from tests.mock_api import VALID_KEY

IPS = [f"45.33.{i // 200}.{i % 200 + 1}" for i in range(40)]


def new_session(db_file, ips=IPS, **kw):
    repo = Repository.open(db_file)
    kw.setdefault("max_age_days", 90)
    kw.setdefault("verbose", True)
    kw.setdefault("demo", False)
    sid = repo.create_session("test", ips, **kw)
    repo.close()
    return sid


class Recorder:
    def __init__(self):
        self.results, self.logs, self.states, self.rates, self.progress = [], [], [], [], []

    def on_progress(self, d, t): self.progress.append((d, t))
    def on_result(self, r): self.results.append(r)
    def on_rate(self, s): self.rates.append(s)
    def on_log(self, m): self.logs.append(m)
    def on_state(self, s): self.states.append(s)


async def run_engine(db_file, sid, mock, key=VALID_KEY, events=None, **cfg):
    async with AbuseIPDBClient(key, base_url=mock.base_url, backoff_base=0.01, max_retries=2) as client:
        engine = CheckEngine(db_file, sid, client, EngineConfig(**cfg), events)
        return await engine.run()


async def test_full_run_respects_concurrency(db_file, mock_api):
    mock_api.latency = 0.03
    sid = new_session(db_file)
    rec = Recorder()
    status = await run_engine(db_file, sid, mock_api, events=rec, concurrency=5)
    assert status == SessionStatus.COMPLETED
    assert len(mock_api.requests) == len(IPS)
    assert mock_api.max_in_flight == 5
    assert rec.progress[-1] == (len(IPS), len(IPS))
    repo = Repository.open(db_file)
    results = repo.session_results(sid)
    assert all(r.status == CheckStatus.OK and r.score == 87 for r in results)
    assert repo.get_rate_state().remaining == 1000 - len(IPS)
    assert repo.get_rate_state().used_today == len(IPS)


async def test_concurrency_setting_lower(db_file, mock_api):
    mock_api.latency = 0.02
    await run_engine(db_file, new_session(db_file, IPS[:12]), mock_api, concurrency=2)
    assert mock_api.max_in_flight == 2


async def test_cache_hit_skips_requests(db_file, mock_api):
    await run_engine(db_file, new_session(db_file, IPS[:10]), mock_api)
    assert len(mock_api.requests) == 10
    sid2 = new_session(db_file, IPS[:10])
    status = await run_engine(db_file, sid2, mock_api)
    assert status == SessionStatus.COMPLETED
    assert len(mock_api.requests) == 10  # ни одного нового запроса
    results = Repository.open(db_file).session_results(sid2)
    assert all(r.status == CheckStatus.CACHED for r in results)


async def test_cache_respects_period_ttl_and_force(db_file, mock_api):
    await run_engine(db_file, new_session(db_file, IPS[:3]), mock_api)
    await run_engine(db_file, new_session(db_file, IPS[:3], max_age_days=30), mock_api)  # другой период
    assert len(mock_api.requests) == 6
    await run_engine(db_file, new_session(db_file, IPS[:3], force_refresh=True), mock_api)
    assert len(mock_api.requests) == 9
    conn = sqlite3.connect(db_file)
    old = (utc_now() - timedelta(hours=25)).isoformat()
    conn.execute("UPDATE cache SET fetched_at=?", (old,))
    conn.commit()
    conn.close()
    await run_engine(db_file, new_session(db_file, IPS[:3]), mock_api, cache_ttl_hours=24)
    assert len(mock_api.requests) == 12  # кэш устарел


async def test_daily_limit_stops_and_keeps_queue(db_file, mock_api):
    mock_api.remaining = 5
    sid = new_session(db_file, IPS[:12])
    status = await run_engine(db_file, sid, mock_api, concurrency=1)
    assert status == SessionStatus.LIMIT
    repo = Repository.open(db_file)
    assert len(repo.pending_ips(sid)) == 7
    state = repo.get_rate_state()
    assert state.remaining == 0 and state.reset_at == mock_api.reset_at
    # повторный запуск до сброса — запросы не отправляются
    before = len(mock_api.requests)
    assert await run_engine(db_file, sid, mock_api) == SessionStatus.LIMIT
    assert len(mock_api.requests) == before
    # после сброса лимита проверка продолжается с места остановки
    mock_api.remaining = 1000
    conn = sqlite3.connect(db_file)
    conn.execute("UPDATE api_state SET value=? WHERE key='reset_at'", (str(utc_now().timestamp() - 1),))
    conn.commit()
    conn.close()
    assert await run_engine(db_file, sid, mock_api) == SessionStatus.COMPLETED
    assert len(repo.pending_ips(sid)) == 0
    asked = [r["ip"] for r in mock_api.requests if r["ip"] in IPS[:12]]
    assert len(asked) == 12 + 1  # 12 успешных + один отклонённый 429


async def test_invalid_key_stops_without_losing_queue(db_file, mock_api):
    sid = new_session(db_file, IPS[:10])
    rec = Recorder()
    status = await run_engine(db_file, sid, mock_api, key="z" * 80, events=rec)
    assert status == SessionStatus.AUTH_ERROR
    assert len(Repository.open(db_file).pending_ips(sid)) == 10
    assert len(mock_api.requests) <= 5
    assert any("Ключ API отклонён" in m for m in rec.logs)


async def test_422_marks_single_ip_error(db_file, mock_api):
    mock_api.behaviors[IPS[0]] = [422]
    sid = new_session(db_file, IPS[:4])
    assert await run_engine(db_file, sid, mock_api) == SessionStatus.COMPLETED
    results = {r.ip: r for r in Repository.open(db_file).session_results(sid)}
    assert results[IPS[0]].status == CheckStatus.ERROR and "422" in results[IPS[0]].error
    assert all(results[ip].status == CheckStatus.OK for ip in IPS[1:4])


async def test_network_loss_pauses_and_resumes(db_file, mock_api):
    sid = new_session(db_file, IPS[:6])
    async with AbuseIPDBClient(VALID_KEY, base_url="http://127.0.0.1:9/api/v2", backoff_base=0.01,
                               max_retries=1, timeout=2) as offline:
        status = await CheckEngine(db_file, sid, offline, EngineConfig()).run()
    assert status == SessionStatus.NETWORK
    assert len(Repository.open(db_file).pending_ips(sid)) == 6
    assert await run_engine(db_file, sid, mock_api) == SessionStatus.COMPLETED


async def test_pause_and_resume(db_file, mock_api):
    mock_api.latency = 0.02
    sid = new_session(db_file, IPS[:30])
    rec = Recorder()
    async with AbuseIPDBClient(VALID_KEY, base_url=mock_api.base_url) as client:
        engine = CheckEngine(db_file, sid, client, EngineConfig(concurrency=3), rec)
        task = asyncio.create_task(engine.run())
        while len(rec.results) < 6:
            await asyncio.sleep(0.01)
        engine.pause()
        await asyncio.sleep(0.1)  # завершаются запросы «в полёте»
        frozen = len(mock_api.requests)
        await asyncio.sleep(0.3)
        assert len(mock_api.requests) == frozen
        assert SessionStatus.PAUSED in rec.states
        assert Repository.open(db_file).get_session(sid).status == SessionStatus.PAUSED
        engine.resume()
        assert await task == SessionStatus.COMPLETED
    assert len(mock_api.requests) == 30


async def test_stop_and_restart_continues_only_pending(db_file, mock_api):
    mock_api.latency = 0.02
    sid = new_session(db_file, IPS)
    rec = Recorder()
    async with AbuseIPDBClient(VALID_KEY, base_url=mock_api.base_url) as client:
        engine = CheckEngine(db_file, sid, client, EngineConfig(), rec)
        task = asyncio.create_task(engine.run())
        while len(rec.results) < 10:
            await asyncio.sleep(0.005)
        engine.stop()
        assert await task == SessionStatus.STOPPED
    repo = Repository.open(db_file)
    done_before = len(IPS) - len(repo.pending_ips(sid))
    assert 10 <= done_before < len(IPS)
    # «перезапуск приложения»: новый движок, новая БД-сессия
    repo.mark_interrupted_sessions()
    assert repo.latest_unfinished_session().id == sid
    requests_before = len(mock_api.requests)
    assert await run_engine(db_file, sid, mock_api) == SessionStatus.COMPLETED
    assert len(mock_api.requests) - requests_before == len(IPS) - done_before
    assert repo.latest_unfinished_session() is None


async def test_crash_during_run_recovers(db_file, mock_api):
    mock_api.latency = 0.02
    sid = new_session(db_file, IPS[:20])
    rec = Recorder()
    async with AbuseIPDBClient(VALID_KEY, base_url=mock_api.base_url) as client:
        engine = CheckEngine(db_file, sid, client, EngineConfig(), rec)
        task = asyncio.create_task(engine.run())
        while len(rec.results) < 5:
            await asyncio.sleep(0.005)
        task.cancel()  # аварийное завершение процесса
        try:
            await task
        except asyncio.CancelledError:
            pass
    repo = Repository.open(db_file)
    assert repo.get_session(sid).status == SessionStatus.RUNNING
    repo.mark_interrupted_sessions()
    assert repo.get_session(sid).status == SessionStatus.PAUSED
    assert await run_engine(db_file, sid, mock_api) == SessionStatus.COMPLETED
    assert all(r.is_checked for r in repo.session_results(sid))


async def test_demo_mode_no_cache_no_rate_state(db_file):
    sid = new_session(db_file, IPS[:15], demo=True)
    async with DemoClient(latency=(0, 0.001)) as client:
        status = await CheckEngine(db_file, sid, client, EngineConfig(demo=True)).run()
    assert status == SessionStatus.COMPLETED
    repo = Repository.open(db_file)
    assert all(r.demo for r in repo.session_results(sid))
    assert repo.cache_size() == 0
    assert repo.get_rate_state().used_today == 0


def test_rate_merge_out_of_order_and_new_window():
    from app.api.ratelimit import RateLimitInfo
    from app.database.repository import RateState

    state = RateState(day=utc_now().date().isoformat())
    state.merge(RateLimitInfo(limit=5000, remaining=4990))
    state.merge(RateLimitInfo(limit=5000, remaining=4988))
    state.merge(RateLimitInfo(limit=5000, remaining=4989))  # опоздавший параллельный ответ
    assert state.remaining == 4988
    state.merge(RateLimitInfo(limit=10000, remaining=9999))  # другой тариф/аккаунт
    assert (state.limit, state.remaining) == (10000, 9999)
    state.reset_at = utc_now().timestamp() - 1  # окно лимита закончилось
    state.merge(RateLimitInfo(limit=10000, remaining=10000))
    assert state.remaining == 10000


async def test_parallel_out_of_order_responses_keep_true_remaining(db_file, mock_api):
    mock_api.daily_limit = mock_api.remaining = 7500  # произвольный тариф, не 1000
    mock_api.jitter = 0.05
    sid = new_session(db_file, IPS)
    assert await run_engine(db_file, sid, mock_api, concurrency=5) == SessionStatus.COMPLETED
    state = Repository.open(db_file).get_rate_state()
    assert (state.limit, state.remaining) == (7500, 7500 - len(IPS))


def test_reset_rate_state(db_file):
    from app.database.repository import RateState

    repo = Repository.open(db_file)
    repo.save_rate_state(RateState(limit=1000, remaining=5, used_today=3, day=utc_now().date().isoformat()))
    repo.reset_rate_state()
    state = repo.get_rate_state()
    assert state.limit is None and state.remaining is None and state.used_today == 0 and not state.synced
