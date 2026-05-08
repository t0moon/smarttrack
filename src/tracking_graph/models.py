from __future__ import annotations

from pydantic import BaseModel, Field


class ColumnRule(BaseModel):
    name: str
    inferred_type: str = "string"
    required: bool = True
    enum_values: list[str] = Field(default_factory=list)
    samples: list[str] = Field(default_factory=list)


class TemplateSpec(BaseModel):
    columns: list[ColumnRule] = Field(default_factory=list)
    column_order: list[str] = Field(default_factory=list)
    row_style_notes: list[str] = Field(default_factory=list)
