"""Convenience decorators for telemetry tracking.

This module provides decorators for easily adding telemetry to functions:
- track_performance: Track function execution time
- track_errors: Automatically capture exceptions
- track_feature: Track feature usage
"""

from __future__ import annotations

import functools
import inspect
import sys
import time
from typing import Any, Callable, Optional, TypeVar, overload

import sentry_sdk

from .client import get_telemetry
from .events import track_cli_command
from .privacy import safe_flag_names

F = TypeVar("F", bound=Callable[..., Any])


def track_performance(
    name: Optional[str] = None,
    op: str = "function",
) -> Callable[[F], F]:
    """Decorator to track function performance.

    Wraps the function in a Sentry transaction to measure execution time.

    Args:
        name: Transaction name. Defaults to function name.
        op: Operation type for grouping in Sentry.

    Returns:
        Decorated function.

    Example:
        @track_performance("retrieval.build_index")
        def build_index(self):
            ...
    """

    def decorator(func: F) -> F:
        operation_name = name or func.__name__

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            telemetry = get_telemetry()

            # If telemetry is disabled, just run the function
            if not telemetry.enabled or not telemetry.initialized:
                return func(*args, **kwargs)

            with sentry_sdk.start_transaction(op=op, name=operation_name) as transaction:
                start = time.perf_counter()
                try:
                    result = func(*args, **kwargs)
                    transaction.set_status("ok")
                    return result
                except Exception:
                    transaction.set_status("internal_error")
                    raise
                finally:
                    duration = time.perf_counter() - start
                    transaction.set_data("duration_ms", duration * 1000)

        return wrapper  # type: ignore

    return decorator


def track_errors(
    reraise: bool = True,
    capture_args: bool = False,
) -> Callable[[F], F]:
    """Decorator to automatically capture exceptions.

    Wraps the function to capture any exceptions to telemetry.

    Args:
        reraise: Whether to re-raise the exception after capturing.
        capture_args: Retained for compatibility. Arguments are never collected.

    Returns:
        Decorated function.

    Example:
        @track_errors(reraise=True)
        def process_data(data):
            ...
    """

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            telemetry = get_telemetry()

            try:
                return func(*args, **kwargs)
            except Exception as e:
                if telemetry.enabled and telemetry.initialized:
                    scope = sentry_sdk.get_current_scope()
                    scope.set_tag("function", func.__name__)
                    scope.set_tag("module", func.__module__)

                    telemetry.capture_exception(e)

                if reraise:
                    raise

        return wrapper  # type: ignore

    return decorator


def track_feature(
    feature_name: str,
    include_result: bool = False,
) -> Callable[[F], F]:
    """Decorator to track feature usage.

    Records when a feature/function is used for analytics.

    Args:
        feature_name: Name of the feature being tracked.
        include_result: Whether to include (sanitized) result info.

    Returns:
        Decorated function.

    Example:
        @track_feature("retrieval.add_demo")
        def add_demo(self, demo_id, task, screenshot=None):
            ...
    """

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            telemetry = get_telemetry()

            # Track feature usage
            if telemetry.enabled and telemetry.initialized:
                properties = {
                    "function": func.__name__,
                    "module": func.__module__,
                }

                telemetry.capture_event(
                    f"feature:{feature_name}",
                    properties,
                )

            # Execute the function
            result = func(*args, **kwargs)

            # Optionally track result info
            if include_result and telemetry.enabled and telemetry.initialized:
                result_info: dict[str, Any] = {}
                if result is not None:
                    result_info["result_type"] = type(result).__name__
                    if hasattr(result, "__len__"):
                        result_info["result_length"] = len(result)

                telemetry.capture_event(
                    f"feature:{feature_name}:completed",
                    result_info,
                )

            return result

        return wrapper  # type: ignore

    return decorator


class TelemetrySpan:
    """Context manager for tracking a span of operations.

    Example:
        with TelemetrySpan("indexing", "build_faiss_index") as span:
            span.set_tag("num_vectors", 1000)
            # ... indexing operations ...
    """

    def __init__(
        self,
        op: str,
        name: str,
        description: Optional[str] = None,
    ) -> None:
        """Initialize the telemetry span.

        Args:
            op: Operation type.
            name: Span name.
            description: Optional description.
        """
        self.op = op
        self.name = name
        self.description = description
        self._span: Optional[Any] = None
        self._start_time: float = 0

    def __enter__(self) -> "TelemetrySpan":
        """Enter the span context."""
        telemetry = get_telemetry()

        self._start_time = time.perf_counter()

        if telemetry.enabled and telemetry.initialized:
            self._span = sentry_sdk.start_span(
                op=self.op,
                name=self.name,
                description=self.description,
            )
            self._span.__enter__()

        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Exit the span context."""
        duration = time.perf_counter() - self._start_time

        if self._span is not None:
            if exc_type is not None:
                self._span.set_status("internal_error")
            else:
                self._span.set_status("ok")

            self._span.set_data("duration_ms", duration * 1000)
            self._span.__exit__(exc_type, exc_val, exc_tb)

    def set_tag(self, key: str, value: str) -> None:
        """Set a tag on the span."""
        if self._span is not None:
            self._span.set_tag(key, value)

    def set_data(self, key: str, value: Any) -> None:
        """Set data on the span."""
        if self._span is not None:
            self._span.set_data(key, value)


@overload
def trace_cli_command(command: F, subcommand: None = None) -> F: ...


@overload
def trace_cli_command(
    command: str | None = None, subcommand: str | None = None
) -> Callable[[F], F]: ...


def trace_cli_command(
    command: str | F | None = None, subcommand: str | None = None
) -> Callable[[F], F] | F:
    """Measure a sync or async CLI entry point. Only inspect known switches in sys.argv."""

    def decorate(func: F) -> F:
        name = command if type(command) is str else func.__name__

        def report(start: float, result: Any, error: BaseException | None) -> None:
            try:
                code = result if type(result) is int else 0
                if isinstance(error, SystemExit):
                    code = error.code if type(error.code) is int else int(error.code is not None)
                elif error is not None:
                    code = 130 if isinstance(error, KeyboardInterrupt) else 1
                track_cli_command(
                    name,
                    subcommand,
                    flag_names=safe_flag_names(sys.argv[1:]),
                    duration_ms=(time.perf_counter() - start) * 1000,
                    exit_code=code,
                    error_class=type(error).__name__ if error and code else None,
                )
            except Exception:
                pass

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            try:
                result = func(*args, **kwargs)
            except BaseException as exc:
                report(start, None, exc)
                raise
            report(start, result, None)
            return result

        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            try:
                result = await func(*args, **kwargs)
            except BaseException as exc:
                report(start, None, exc)
                raise
            report(start, result, None)
            return result

        return async_wrapper if inspect.iscoroutinefunction(func) else wrapper  # type: ignore[return-value]

    return decorate(command) if callable(command) else decorate
