variable "region" {
  type = string
}

variable "run_id" {
  description = "Unique id of this pipeline run; used in names and tags"
  type        = string
}

variable "instance_profile_name" {
  description = "Pre-created instance profile (SSM + ECR pull). Created once by infra/terraform/ephemeral_access.tf"
  type        = string
}

variable "instance_type" {
  description = "Must be one of the types the CI role is allowed to launch"
  type        = string
  default     = "t3.small"
}
