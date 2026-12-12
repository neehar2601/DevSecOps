variable "github_repo" {
  description = "GitHub repository allowed to push images, as owner/name"
  type        = string
}

variable "github_oidc_subject" {
  description = <<-EOT
    Exact OIDC "sub" claim allowed to assume the push role. Leave null to use the classic
    format (repo:owner/name:ref:refs/heads/main). GitHub can instead issue IDs in the claim,
    e.g. repo:owner@123/name@456:ref:refs/heads/main: print the real value in a workflow
    run and pass it here. The ID form is stricter, since it survives repo renames/transfers.
  EOT
  type        = string
  default     = null
}

variable "create_oidc_provider" {
  description = "Set false if the account already has the GitHub OIDC provider (only one per URL is allowed)"
  type        = bool
  default     = true
}

variable "ecr_repository_name" {
  type    = string
  default = "secure-api"
}

# ---------- ECR ----------
# Standard "enable IAM policies" key policy: the account root principal is what lets
# IAM policies govern the key. Resource "*" in a key policy means "this key".
data "aws_iam_policy_document" "kms" {
  #checkov:skip=CKV_AWS_111:Key policy resource * refers to the key itself
  #checkov:skip=CKV_AWS_356:Key policy resource * refers to the key itself
  #checkov:skip=CKV_AWS_109:Account-root admin statement is the default key policy pattern
  statement {
    sid       = "AccountAdmin"
    actions   = ["kms:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
  }
}

resource "aws_kms_key" "ecr" {
  description         = "ECR encryption for ${var.ecr_repository_name}"
  enable_key_rotation = true
  policy              = data.aws_iam_policy_document.kms.json
}

resource "aws_ecr_repository" "api" {
  name                 = var.ecr_repository_name
  image_tag_mutability = "IMMUTABLE" # a tag can never be repointed to different content

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.ecr.arn
  }
}

resource "aws_ecr_lifecycle_policy" "api" {
  repository = aws_ecr_repository.api.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last 30 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 30 }
      action       = { type = "expire" }
    }]
  })
}

# ---------- GitHub OIDC ----------
resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  # AWS validates GitHub's certificate chain itself; value kept for older provider versions
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

data "aws_caller_identity" "current" {}

locals {
  oidc_subject      = coalesce(var.github_oidc_subject, "repo:${var.github_repo}:ref:refs/heads/main")
  oidc_provider_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : "arn:aws:iam::${data.aws_caller_identity.current.account_id}:oidc-provider/token.actions.githubusercontent.com"
}

data "aws_iam_policy_document" "trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.oidc_provider_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    # Only the main branch of this one repo can assume the role
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [local.oidc_subject]
    }
  }
}

resource "aws_iam_role" "github_push" {
  name                 = "github-actions-ecr-push"
  assume_role_policy   = data.aws_iam_policy_document.trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "push" {
  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # this action does not support resource-level permissions
  }
  statement {
    sid = "PushToOneRepo"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:DescribeImages",
      "ecr:GetDownloadUrlForLayer",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart",
    ]
    resources = [aws_ecr_repository.api.arn]
  }
}

resource "aws_iam_role_policy" "push" {
  role   = aws_iam_role.github_push.id
  policy = data.aws_iam_policy_document.push.json
}

output "ecr_repository_url" { value = aws_ecr_repository.api.repository_url }
output "github_role_arn" { value = aws_iam_role.github_push.arn }
