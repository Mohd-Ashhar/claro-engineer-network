-- LangGraph addresses its checkpoint tables without a schema name. Setting the
-- path on the role works through a connection pooler; a startup option does not.
alter role app_backend set search_path = public, langgraph;
