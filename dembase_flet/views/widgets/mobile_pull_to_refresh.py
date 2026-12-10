"""
=============================================================================
DemBase v3 — views/widgets/mobile_pull_to_refresh.py  (Flet 1.0.1)
Pull-to-Refresh Mobile Anti-Freeze baseado em `on_scroll` nativo (overscroll).

Mecanismo verificado no Flet 1.0.1 instalado (`PULL_TO_REFRESH_MECHANISM = "on_scroll_overscroll"`):
  - `ft.RefreshIndicator` não existe no Flet 1.0.1 instalado; portanto utiliza-se
    EXCLUSIVAMENTE o evento nativo `on_scroll` do container rolável principal
    (`scroll_interval=150`), detectando `event_type == "overscroll"` no topo
    (`pixels <= 0`) com `overscroll <= -35` (ou acúmulo leve de overscroll
    negativo no topo em um único gesto).
  - Sem arraste vertical manual: 100% baseado no scroll nativo do Flutter
    (zero flood no WebSocket, zero congelamento de UI).
  - Anti-Reentrância & Anti-Flood:
      * Trava `is_refreshing = True` durante toda a execução do callback.
      * Cooldown mínimo de `1.5s` (`cooldown_s=1.5`, clock injetável para testes).
      * Rolagem normal (`pixels > 0`) ou overscroll abaixo do limiar retorna em
        no-op imediato (ZERO `.update()`).
  - Indicador discreto no topo (`ft.ProgressRing(18x18)` + `"Atualizando..."`),
    visível apenas durante o refresh e atualizado exclusivamente via
    `self.indicator.update()` (JAMAIS `page.update()` durante o scroll).
  - Tratamento resiliente (`try / except / finally`): exibe feedback amigável
    em erro de rede e SEMPRE oculta o indicador e libera `is_refreshing = False`.
  - Blindagem Anti-Gray-Box Flet 1.0.1 (Dark & Light Mode) e isolamento total
    por instância (zero estado global mutável entre usuários).
=============================================================================
"""
from __future__ import annotations

import asyncio
import inspect
import math
import time
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.theme import RADIUS_FULL, borda, pad

PULL_TO_REFRESH_MECHANISM: str = "on_scroll_overscroll"

DEFAULT_OVERSCROLL_THRESHOLD: float = -35.0
DEFAULT_COOLDOWN_SECONDS: float = 1.5
DEFAULT_SCROLL_INTERVAL_MS: int = 150
DEFAULT_OVERSCROLL_GESTURE_WINDOW_S: float = 0.8
DEFAULT_ERROR_MESSAGE: str = "Não foi possível atualizar. Tente novamente."


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _normalizar_event_type(event_type: Any) -> str:
    raw = getattr(event_type, "value", event_type)
    txt = str(raw or "").strip().lower()
    if "." in txt:
        txt = txt.rsplit(".", 1)[-1]
    return txt


# =============================================================================
# FUNÇÃO PURA TESTÁVEL — DECISÃO DE DISPARO DO PULL-TO-REFRESH
# =============================================================================
def deve_disparar_pull_to_refresh(
    event_type: Any,
    pixels: float | int | None,
    overscroll: float | int | None,
    *,
    threshold: float = DEFAULT_OVERSCROLL_THRESHOLD,
    is_refreshing: bool = False,
    elapsed_since_last: float = 999.0,
    cooldown_s: float = DEFAULT_COOLDOWN_SECONDS,
) -> bool:
    """
    Avalia de forma pura e determinística se um evento de scroll nativo no topo
    deve disparar o Pull-to-Refresh:
      - Retorna `False` se `is_refreshing=True` (trava de reentrância).
      - Retorna `False` se `elapsed_since_last < cooldown_s` (cooldown mínimo).
      - Retorna `False` se `event_type` não for `"overscroll"` (`ft.ScrollType.OVERSCROLL`).
      - Retorna `False` se `pixels` não for finito ou `pixels > 0` (meio da tela).
      - Retorna `False` se `overscroll` não for finito ou não atingiu o limiar negativo
        (`overscroll <= -abs(threshold)`, padrão `-35.0`).
    """
    if bool(is_refreshing):
        return False

    cd = _safe_float(cooldown_s, DEFAULT_COOLDOWN_SECONDS)
    if cd is None or cd < 0.0:
        cd = DEFAULT_COOLDOWN_SECONDS

    elapsed = _safe_float(elapsed_since_last, None)
    if elapsed is None or elapsed < cd:
        return False

    if _normalizar_event_type(event_type) != "overscroll":
        return False

    px = _safe_float(pixels, None)
    if px is None or px > 0.0:
        return False

    ov = _safe_float(overscroll, None)
    if ov is None:
        return False

    thr_raw = _safe_float(threshold, DEFAULT_OVERSCROLL_THRESHOLD)
    thr = -abs(thr_raw if thr_raw is not None else abs(DEFAULT_OVERSCROLL_THRESHOLD))
    if thr >= 0.0:
        thr = DEFAULT_OVERSCROLL_THRESHOLD

    return ov <= thr


# =============================================================================
# COMPONENTE MOBILE PULL-TO-REFRESH (ANTI-FREEZE / ANTI-GRAY-BOX)
# =============================================================================
class MobilePullToRefresh:
    """
    Controlador leve de Pull-to-Refresh Mobile via `on_scroll` nativo (`overscroll`)
    para o container rolável principal (`ft.Column(scroll=ft.ScrollMode.AUTO)`).

    Uso típico em `shell_view.py`:
        ptr = MobilePullToRefresh(page=page, on_refresh=on_refresh, is_dark=eh_dark)
        ptr.attach_to_scroll_column(area_conteudo.content)
    """

    PULL_TO_REFRESH_MECHANISM: str = PULL_TO_REFRESH_MECHANISM

    def __init__(
        self,
        *,
        on_refresh: Callable[[], Any] | None,
        page: ft.Page | None = None,
        is_dark: bool | None = None,
        threshold: float = DEFAULT_OVERSCROLL_THRESHOLD,
        cooldown_s: float = DEFAULT_COOLDOWN_SECONDS,
        scroll_interval: int = DEFAULT_SCROLL_INTERVAL_MS,
        clock: Callable[[], float] | None = None,
        error_message: str = DEFAULT_ERROR_MESSAGE,
        label_texto: str = "Atualizando...",
    ) -> None:
        self.page: ft.Page | None = page
        self.on_refresh: Callable[[], Any] | None = on_refresh
        self.threshold: float = -abs(
            _safe_float(threshold, abs(DEFAULT_OVERSCROLL_THRESHOLD))
            or abs(DEFAULT_OVERSCROLL_THRESHOLD)
        )
        cd = _safe_float(cooldown_s, DEFAULT_COOLDOWN_SECONDS)
        self.cooldown_s: float = max(0.0, cd if cd is not None else DEFAULT_COOLDOWN_SECONDS)
        try:
            self.scroll_interval: int = max(50, int(scroll_interval or DEFAULT_SCROLL_INTERVAL_MS))
        except (TypeError, ValueError):
            self.scroll_interval = DEFAULT_SCROLL_INTERVAL_MS

        self._clock: Callable[[], float] = clock if callable(clock) else time.monotonic
        self.error_message: str = str(error_message or DEFAULT_ERROR_MESSAGE)
        self.label_texto: str = str(label_texto or "Atualizando...")

        self.is_refreshing: bool = False
        self.last_refresh_at: float | None = None
        self._overscroll_acumulado: float = 0.0
        self._last_overscroll_at: float | None = None

        dark_mode = (
            bool(is_dark)
            if is_dark is not None
            else (T.obter_tema_sessao(page) == "dark" if page is not None else bool(T.IS_DARK))
        )
        self.is_dark: bool = dark_mode
        self.tokens: dict[str, Any] = T.get_desktop_tokens(dark_mode)

        self.indicator: ft.Container = self._build_indicator()

    def _build_indicator(self) -> ft.Container:
        """Indicador compacto e discreto no topo (visível somente durante o refresh)."""
        tk = self.tokens
        return ft.Container(
            data="mobile_pull_to_refresh_indicator",
            height=40,
            visible=False,
            alignment=ft.Alignment(0, 0),
            padding=pad(v=4),
            content=ft.Container(
                padding=pad(h=14, v=6),
                border_radius=RADIUS_FULL,
                bgcolor=tk["surface_container"],
                border=borda(1, tk["outline"]),
                shadow=tk.get("card_shadow"),
                content=ft.Row(
                    spacing=8,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.ProgressRing(
                            width=18,
                            height=18,
                            stroke_width=2.2,
                            color=tk["primary"],
                        ),
                        ft.Text(
                            self.label_texto,
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_surface"],
                            max_lines=1,
                        ),
                    ],
                ),
            ),
        )

    def _now(self) -> float:
        try:
            val = float(self._clock())
            return val if math.isfinite(val) else time.monotonic()
        except Exception:
            return time.monotonic()

    def _elapsed_since_last(self) -> float:
        if self.last_refresh_at is None:
            return 999999.0
        return max(0.0, self._now() - self.last_refresh_at)

    def _update_indicator_only(self) -> None:
        """Atualiza EXCLUSIVAMENTE o indicador visual do topo (jamais `page.update()`)."""
        try:
            self.indicator.update()
        except Exception:
            pass

    def _mostrar_erro_amigavel(self, ex: Exception) -> None:
        print(f"[MobilePullToRefresh] Erro ao atualizar tela: {ex}")
        if self.page is None:
            return
        try:
            T.mostrar_feedback(self.page, self.error_message, "erro")
        except Exception:
            pass

    def _finalizar_refresh(self) -> None:
        self.indicator.visible = False
        self._update_indicator_only()
        self.last_refresh_at = self._now()
        self._overscroll_acumulado = 0.0
        self._last_overscroll_at = None
        self.is_refreshing = False

    def _agendar_corrotina(self, coro_fn: Callable[[], Any]) -> bool:
        """Agenda execução assíncrona segura (page.run_task -> running loop -> asyncio.run)."""
        if self.page is not None and callable(getattr(self.page, "run_task", None)):
            try:
                self.page.run_task(coro_fn)
                return True
            except Exception:
                pass
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None and loop.is_running():
            try:
                loop.create_task(coro_fn())
                return True
            except Exception:
                pass
        try:
            asyncio.run(coro_fn())
            return True
        except Exception:
            return False

    # ── Handlers de scroll e disparo do refresh ──────────────────────────────
    def handle_scroll(self, e: Any = None) -> bool:
        """
        Handler ultra-leve conectado a `on_scroll` do container rolável principal.
        Retorna `True` se disparou atualização; `False` em no-op (ZERO `.update()`).
        """
        if e is None or not callable(self.on_refresh):
            return False

        ev_type = _normalizar_event_type(getattr(e, "event_type", None))
        px = _safe_float(getattr(e, "pixels", None), None)
        ov = _safe_float(getattr(e, "overscroll", None), None)

        # Limpa acumulador ao finalizar gesto, rolar para baixo ou sair do topo
        if ev_type in ("end", "start") or (px is not None and px > 0.0) or (ov is not None and ov >= 0.0):
            self._overscroll_acumulado = 0.0
            self._last_overscroll_at = None
            return False

        if ev_type != "overscroll" or px is None or px > 0.0 or ov is None or ov >= 0.0:
            return False

        agora = self._now()
        if (
            self._last_overscroll_at is not None
            and (agora - self._last_overscroll_at) > DEFAULT_OVERSCROLL_GESTURE_WINDOW_S
        ):
            self._overscroll_acumulado = 0.0

        self._last_overscroll_at = agora
        self._overscroll_acumulado += ov
        overscroll_efetivo = min(ov, self._overscroll_acumulado)

        if not deve_disparar_pull_to_refresh(
            ev_type,
            px,
            overscroll_efetivo,
            threshold=self.threshold,
            is_refreshing=self.is_refreshing,
            elapsed_since_last=self._elapsed_since_last(),
            cooldown_s=self.cooldown_s,
        ):
            return False

        return self.trigger_refresh()

    def trigger_refresh(self, *, force: bool = False) -> bool:
        """
        Dispara a atualização respeitando trava de reentrância e cooldown.
        Suporta `on_refresh` síncrono (`def`) e assíncrono (`async def`).
        """
        if not callable(self.on_refresh):
            return False
        if self.is_refreshing:
            return False
        if not force and self._elapsed_since_last() < self.cooldown_s:
            return False

        self.is_refreshing = True
        self._overscroll_acumulado = 0.0
        self._last_overscroll_at = None
        self.indicator.visible = True
        self._update_indicator_only()

        if inspect.iscoroutinefunction(self.on_refresh):
            async def _exec_async() -> None:
                try:
                    res = self.on_refresh()  # type: ignore[misc]
                    if inspect.isawaitable(res):
                        await res
                except Exception as ex:
                    self._mostrar_erro_amigavel(ex)
                finally:
                    self._finalizar_refresh()

            agendado = self._agendar_corrotina(_exec_async)
            if not agendado:
                self._finalizar_refresh()
                return False
            return True

        agendado_async = False
        try:
            res = self.on_refresh()
            if inspect.isawaitable(res):
                async def _await_res() -> None:
                    try:
                        await res
                    except Exception as ex_a:
                        self._mostrar_erro_amigavel(ex_a)
                    finally:
                        self._finalizar_refresh()

                agendado_async = self._agendar_corrotina(_await_res)
                if not agendado_async:
                    if hasattr(res, "close"):
                        try:
                            res.close()
                        except Exception:
                            pass
                    return False
                return True
        except Exception as ex:
            self._mostrar_erro_amigavel(ex)
        finally:
            if not agendado_async:
                self._finalizar_refresh()
        return True

    async def trigger_refresh_async(self, *, force: bool = False) -> bool:
        """Versão assíncrona aguardável de `trigger_refresh` (útil em fluxos/testes async)."""
        if not callable(self.on_refresh):
            return False
        if self.is_refreshing:
            return False
        if not force and self._elapsed_since_last() < self.cooldown_s:
            return False

        self.is_refreshing = True
        self._overscroll_acumulado = 0.0
        self._last_overscroll_at = None
        self.indicator.visible = True
        self._update_indicator_only()

        try:
            res = self.on_refresh()
            if inspect.isawaitable(res):
                await res
        except Exception as ex:
            self._mostrar_erro_amigavel(ex)
        finally:
            self._finalizar_refresh()
        return True

    # ── Integração limpa no container rolável principal do Shell ─────────────
    def attach_to_scroll_column(self, scroll_column: ft.Column) -> ft.Column:
        """
        Conecta o Pull-to-Refresh diretamente à `ft.Column` rolável principal
        (sem criar scroll vertical aninhado e sem captura manual de drag):
          - Insere `self.indicator` no topo (`controls[0]`).
          - Define `scroll_interval=150` e `on_scroll=self.handle_scroll`
            (preservando eventual `on_scroll` já existente).
        """
        if not isinstance(scroll_column, ft.Column):
            return scroll_column

        scroll_column.scroll_interval = self.scroll_interval

        prev_on_scroll = getattr(scroll_column, "on_scroll", None)
        if callable(prev_on_scroll) and prev_on_scroll is not self.handle_scroll:
            def _chained_on_scroll(e: Any) -> None:
                self.handle_scroll(e)
                try:
                    prev_on_scroll(e)
                except Exception:
                    pass
            scroll_column.on_scroll = _chained_on_scroll
        else:
            scroll_column.on_scroll = self.handle_scroll

        if self.indicator not in scroll_column.controls:
            scroll_column.controls.insert(0, self.indicator)

        scroll_column._dembase_pull_to_refresh = self
        return scroll_column

    def wrap_scrollable(
        self,
        content: ft.Control,
        *,
        spacing: float = 0.0,
        expand: bool = True,
    ) -> ft.Column:
        """
        Cria um `ft.Column(scroll=ft.ScrollMode.AUTO)` já conectado ao Pull-to-Refresh
        para uso standalone ou em testes sem depender do `shell_view.py`.
        """
        col = ft.Column(
            expand=expand,
            scroll=ft.ScrollMode.AUTO,
            spacing=max(0.0, _safe_float(spacing, 0.0) or 0.0),
            controls=[content] if content is not None else [],
        )
        return self.attach_to_scroll_column(col)
