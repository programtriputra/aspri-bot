"""
ASBAS — AI Sales & Business Automation System

Foundation package for turning aspri-bot into a full AI-driven sales and
business automation platform. Modules:

- db          : SQLite persistence layer and schema bootstrap
- crm         : Customer relationship management (contacts, tags, history)
- catalog     : Product / service catalogue
- intent      : AI-based intent classification and lead scoring
- funnel      : Smart sales funnel (qualify → recommend → quote → follow-up)
- invoice     : Invoice, quotation, and document generator
- tasks       : Task / project management
- analytics   : Business analytics & KPI queries
- broadcast   : Broadcast and retargeting engine
- handlers    : Telegram command handlers exposing ASBAS to the owner
"""

__version__ = "0.1.0"
