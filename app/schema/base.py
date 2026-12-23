"""The base class of every request and response model."""

from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    # A response always carries every field, defaults included, so the OpenAPI schema marks them all
    # required. The frontend's types are generated from it. Request models are unaffected: there a
    # field with a default stays optional.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
