"""Join independently developed catalog previews and website quota history.

Both branches are additive and must be present before a new release starts.
Do not rewrite either applied revision or change business data in the merge.
"""
revision = '0017_merge_catalog_quota'
down_revision = ('0015_outfit_combinations', '0016_website_quota')
branch_labels = depends_on = None


def upgrade():
    pass


def downgrade():
    raise RuntimeError('Do not split deployed member quota and catalog histories.')
