from contextvars import ContextVar

# The id of the HTTP request currently being handled ("-" outside a request). Set by the request middleware
# and read by the logging filter, so every log line can be traced back to one request.
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")