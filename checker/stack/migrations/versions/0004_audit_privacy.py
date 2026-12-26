"""Minimise audit IP metadata; legacy IPs lose their unmasked representation."""
from alembic import op
import sqlalchemy as sa
revision='0004_audit_privacy'
down_revision='0003_admin_audit'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('admin_audit',sa.Column('ip_ciphertext',sa.Text(),nullable=True))
    op.execute("INSERT INTO settings(key,value) VALUES ('emergency',0)")
    op.execute("UPDATE admin_audit SET ip=CASE WHEN ip='unknown' THEN 'unknown' WHEN char_length(ip)>4 THEN '•••• '||right(ip,4) ELSE '••••' END WHERE ip NOT LIKE '••••%'")
def downgrade():
    # Plaintext original IP is intentionally not restored.
    op.execute("DELETE FROM settings WHERE key='emergency'")
    op.drop_column('admin_audit','ip_ciphertext')
