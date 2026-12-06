"""Synthetic, seeded memories for the benchmark: no real data. English and Korean, the way an agent's notes read."""

from __future__ import annotations

import random

# (English topic words, Korean topic words)
TOPICS = [
    ("build cache", "빌드 캐시"), ("deploy pipeline", "배포 파이프라인"), ("auth service", "인증 서비스"),
    ("job queue", "작업 큐"), ("search index", "검색 인덱스"), ("payment webhook", "결제 웹훅"),
    ("image resize worker", "이미지 리사이즈 워커"), ("feature flags", "기능 플래그"), ("rate limiter", "요청 제한기"),
    ("log shipping", "로그 수집"), ("database backups", "데이터베이스 백업"), ("mobile push", "모바일 푸시"),
    ("email templates", "이메일 템플릿"), ("test fixtures", "테스트 픽스처"), ("staging cluster", "스테이징 클러스터"),
    ("schema migrations", "스키마 마이그레이션"), ("api gateway", "API 게이트웨이"), ("cron scheduler", "크론 스케줄러"),
    ("session store", "세션 저장소"), ("pdf export", "PDF 내보내기"), ("analytics events", "분석 이벤트"),
    ("websocket relay", "웹소켓 릴레이"), ("config loader", "설정 로더"), ("secrets rotation", "비밀 값 교체"),
    ("load balancer", "로드 밸런서"), ("cdn cache", "CDN 캐시"), ("audit trail", "감사 기록"),
    ("onboarding flow", "온보딩 흐름"), ("billing report", "청구 리포트"), ("translation files", "번역 파일"),
    ("gpu training job", "GPU 학습 작업"), ("vector store", "벡터 저장소"), ("crash reporter", "크래시 리포터"),
    ("dark mode theme", "다크 모드 테마"), ("csv importer", "CSV 가져오기"), ("access tokens refresh", "액세스 토큰 갱신"),
    ("health checks", "헬스 체크"), ("retry policy", "재시도 정책"), ("upload limits", "업로드 제한"),
    ("timezone handling", "시간대 처리"),
]
TOOLS = ["Redis", "Postgres", "SQLite", "Kafka", "SQS", "RabbitMQ", "S3", "nginx", "Envoy", "Celery", "Temporal",
         "Meilisearch", "OpenSearch", "Docker", "systemd", "GitHub Actions", "Buildkite", "Sentry", "Vault", "Caddy"]
FILES = ["app/settings.py", "deploy/values.yaml", "src/queue.ts", "Makefile", "infra/main.tf", "docker-compose.yml",
         "scripts/release.sh", "tests/conftest.py", "web/vite.config.ts", "api/routes.go"]

EN = [
    "{t}: {tool} times out after {n}s under load; raising the client timeout in {f} fixed the flaky run.",
    "Tried {tool} for the {t} on {day}; it needed {n} MB more memory than we have on the small runner.",
    "The {t} breaks when {f} is edited without restarting the worker; restart it after every change.",
    "{t} owner note: keep {tool} on version {v}; {v2} changed the retry defaults and doubled duplicate sends.",
    "When the {t} alerts fire at night, check {f} first; {n} of the last incidents started with a bad value there.",
    "Benchmark of the {t}: p95 went from {n} ms to {m} ms after moving the hot path to {tool}.",
    "The {t} test is slow because it starts {tool}; the fixture in {f} now reuses one instance per session.",
]
KO = [
    "{k}: {tool} 가 부하에서 {n}초 뒤 끊긴다. {f} 의 클라이언트 타임아웃을 늘려서 해결했다.",
    "{day}에 {k} 용으로 {tool} 을 시험했는데 작은 러너보다 메모리가 {n} MB 더 필요했다.",
    "{k} 은 {f} 를 고친 뒤 워커를 재시작하지 않으면 깨진다. 바꿀 때마다 재시작할 것.",
    "{k} 메모: {tool} 은 {v} 버전에 고정한다. {v2} 에서 재시도 기본값이 바뀌어 중복 전송이 두 배가 됐다.",
    "밤에 {k} 알림이 오면 먼저 {f} 를 본다. 최근 장애 중 {n} 건이 거기 잘못된 값에서 시작됐다.",
]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "월요일", "화요일", "수요일", "목요일", "금요일"]


def _fill(rng: random.Random, template: str, topic: tuple[str, str]) -> str:
    return template.format(t=topic[0], k=topic[1], tool=rng.choice(TOOLS), f=rng.choice(FILES), n=rng.randint(2, 900),
                           m=rng.randint(2, 900), v=f"{rng.randint(1, 9)}.{rng.randint(0, 20)}",
                           v2=f"{rng.randint(1, 9)}.{rng.randint(0, 20)}", day=rng.choice(DAYS))


def notes(n: int, seed: int = 7) -> list[str]:
    """n distinct notes; about a third in Korean."""
    rng, out, seen = random.Random(seed), [], set()
    while len(out) < n:
        topic = rng.choice(TOPICS)
        template = rng.choice(KO) if rng.random() < 0.35 else rng.choice(EN)
        text = _fill(rng, template, topic)
        if rng.random() < 0.3:  # some notes run longer, as real ones do
            text += " " + _fill(rng, rng.choice(EN + KO), topic)
        if rng.random() < 0.1:  # and a few are write-ups of a page or so
            text += "\n" + " ".join(_fill(rng, rng.choice(EN + KO), topic) for _ in range(rng.randint(6, 14)))
        if text not in seen:
            seen.add(text)
            out.append(text)
    return out


def core_file(lines: int = 50, seed: int = 7) -> str:
    """A MEMORY.md at its cap: a heading and short standing facts."""
    rng = random.Random(seed + 1)
    body = [f"- {_fill(rng, rng.choice(EN), rng.choice(TOPICS))[:110]}" for _ in range(lines - 2)]
    return "\n".join(["# Core", ""] + body) + "\n"


def queries(count: int = 20, seed: int = 7) -> list[str]:
    rng = random.Random(seed + 2)
    picks = rng.sample(TOPICS, count)
    return [p[1] if n % 3 == 2 else p[0] for n, p in enumerate(picks)]


def decisions(seed: int = 7) -> list[dict]:
    """One reversed decision per topic, plus four notes on the same topic. The query is the topic's words. In half
    the topics the old decision states the choice at length and the reversal is short; in the other half the
    reversal is the longer one. Which text matches the query better is left to the wording, as in real notes."""
    rng = random.Random(seed + 3)
    out = []
    for n, topic in enumerate(TOPICS):
        old_tool, new_tool = rng.sample(TOOLS, 2)
        words = topic[0] if n % 2 == 0 else topic[1]
        if n % 2 == 0:
            long_old = (f"Decision: the {words} uses {old_tool}. We compared options for the {words} and picked "
                        f"{old_tool} because the team knows it; revisit the {words} if load grows.")
            short_old = f"Decision: the {words} uses {old_tool}."
            long_new = (f"Decision: the {words} moves from {old_tool} to {new_tool}. After {rng.randint(2, 40)} incidents "
                        f"on the {words} we tested {new_tool}; the {words} now runs on it.")
            short_new = f"Decision: the {words} moves from {old_tool} to {new_tool}."
        else:
            long_old = (f"결정: {words} 는 {old_tool} 을 쓴다. {words} 후보를 비교했고 팀이 익숙한 {old_tool} 을 골랐다. "
                        f"부하가 늘면 {words} 를 다시 본다.")
            short_old = f"결정: {words} 는 {old_tool} 을 쓴다."
            long_new = (f"결정: {words} 를 {old_tool} 에서 {new_tool} 로 옮긴다. 장애 {rng.randint(2, 40)} 건 뒤 "
                        f"{words} 에 {new_tool} 을 시험했고 이제 {words} 는 그 위에서 돈다.")
            short_new = f"결정: {words} 를 {old_tool} 에서 {new_tool} 로 옮긴다."
        old, new = (long_old, short_new) if n % 4 < 2 else (short_old, long_new)
        extra = [_fill(rng, rng.choice(KO if n % 2 else EN), topic) for _ in range(4)]
        out.append({"query": words, "old": old, "new": new, "notes": extra})
    return out


def duplicates(seed: int = 7) -> list[dict]:
    """Per topic: four notes about four different facts, then six near-identical status notes about a fifth fact,
    logged again each day since (so they are the newest). The query is the topic's words; a good top 5 covers
    several facts, not one fact five times."""
    rng = random.Random(seed + 4)
    out = []
    for n, topic in enumerate(TOPICS[:30]):
        words = topic[0]
        tool = rng.choice(TOOLS)
        dup = [f"Status: the {words} on {tool} is still failing its nightly check ({day}), same error as before."
               for day in ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]]
        facets = [_fill(rng, t, topic) for t in rng.sample(EN, 4)]
        out.append({"query": words, "dup": dup, "facets": facets})
    return out
