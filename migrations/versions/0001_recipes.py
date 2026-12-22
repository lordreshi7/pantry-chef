"""Create the initial Pantry Chef schema. Frozen independently of live models."""

from alembic import op
import sqlalchemy as sa

revision = "0001_recipes"
down_revision = None
branch_labels = None
depends_on = None


#========================
#Application schema
#========================

def upgrade() -> None:
    """Create parent tables before dependent recipes and ordered lines."""
    op.create_table('allergens',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('canonical_name', sa.String(length=255, collation='utf8mb4_bin'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('canonical_name'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_table('equipment',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('canonical_name', sa.String(length=255, collation='utf8mb4_bin'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('canonical_name'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_table('ingredients',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('canonical_name', sa.String(length=255, collation='utf8mb4_bin'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('canonical_name'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_table('sources',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('identity', sa.String(length=64), nullable=False),
        sa.Column('source_type', sa.Text(), nullable=False),
        sa.Column('source_name', sa.Text(), nullable=False),
        sa.Column('source_url', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('identity'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_table('recipes',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('source_id', sa.BigInteger(), nullable=False),
        sa.Column('external_recipe_id', sa.String(length=255, collation='utf8mb4_bin'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('cuisine', sa.Text(), nullable=True),
        sa.Column('servings', sa.Integer(), nullable=True),
        sa.Column('prep_time_mins', sa.Integer(), nullable=True),
        sa.Column('cook_time_mins', sa.Integer(), nullable=True),
        sa.Column('difficulty', sa.Text(), nullable=True),
        sa.Column('dietary_classification', sa.Text(), nullable=True),
        sa.Column('allergen_absence_confirmed', sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(['source_id'], ['sources.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_id', 'external_recipe_id', name='uq_recipe_source_external'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_table('recipe_allergens',
        sa.Column('allergen_id', sa.BigInteger(), nullable=False),
        sa.Column('raw_name', sa.Text(), nullable=False),
        sa.Column('recipe_id', sa.BigInteger(), nullable=False),
        sa.Column('position', sa.Integer(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(['allergen_id'], ['allergens.id'], ),
        sa.ForeignKeyConstraint(['recipe_id'], ['recipes.id'], ),
        sa.PrimaryKeyConstraint('recipe_id', 'position'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_recipe_allergens_allergen_id'), 'recipe_allergens', ['allergen_id'], unique=False)
    op.create_table('recipe_equipment',
        sa.Column('equipment_id', sa.BigInteger(), nullable=False),
        sa.Column('raw_name', sa.Text(), nullable=False),
        sa.Column('size_relative', sa.Text(), nullable=True),
        sa.Column('size_abs', sa.Text(), nullable=True),
        sa.Column('material', sa.Text(), nullable=True),
        sa.Column('recipe_id', sa.BigInteger(), nullable=False),
        sa.Column('position', sa.Integer(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(['equipment_id'], ['equipment.id'], ),
        sa.ForeignKeyConstraint(['recipe_id'], ['recipes.id'], ),
        sa.PrimaryKeyConstraint('recipe_id', 'position'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_recipe_equipment_equipment_id'), 'recipe_equipment', ['equipment_id'], unique=False)
    op.create_table('recipe_ingredients',
        sa.Column('ingredient_id', sa.BigInteger(), nullable=False),
        sa.Column('raw_name', sa.Text(), nullable=False),
        sa.Column('quantity', sa.Double(), nullable=True),
        sa.Column('unit', sa.Text(), nullable=True),
        sa.Column('optional', sa.Boolean(), nullable=False),
        sa.Column('preparation', sa.Text(), nullable=True),
        sa.Column('size', sa.Text(), nullable=True),
        sa.Column('recipe_id', sa.BigInteger(), nullable=False),
        sa.Column('position', sa.Integer(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(['ingredient_id'], ['ingredients.id'], ),
        sa.ForeignKeyConstraint(['recipe_id'], ['recipes.id'], ),
        sa.PrimaryKeyConstraint('recipe_id', 'position'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_index(op.f('ix_recipe_ingredients_ingredient_id'), 'recipe_ingredients', ['ingredient_id'], unique=False)
    op.create_table('recipe_source_pages',
        sa.Column('page_number', sa.Integer(), nullable=False),
        sa.Column('recipe_id', sa.BigInteger(), nullable=False),
        sa.Column('position', sa.Integer(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(['recipe_id'], ['recipes.id'], ),
        sa.PrimaryKeyConstraint('recipe_id', 'position'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )
    op.create_table('recipe_steps',
        sa.Column('step_number', sa.Integer(), nullable=False),
        sa.Column('instruction', sa.Text(), nullable=False),
        sa.Column('duration_mins', sa.Integer(), nullable=True),
        sa.Column('recipe_id', sa.BigInteger(), nullable=False),
        sa.Column('position', sa.Integer(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(['recipe_id'], ['recipes.id'], ),
        sa.PrimaryKeyConstraint('recipe_id', 'position'),
        mysql_charset='utf8mb4',
        mysql_engine='InnoDB'
    )


def downgrade() -> None:
    """Drop dependents first. Each table owns its indexes."""
    op.drop_table("recipe_steps")
    op.drop_table("recipe_source_pages")
    op.drop_table("recipe_ingredients")
    op.drop_table("recipe_equipment")
    op.drop_table("recipe_allergens")
    op.drop_table("recipes")
    op.drop_table("sources")
    op.drop_table("ingredients")
    op.drop_table("equipment")
    op.drop_table("allergens")
