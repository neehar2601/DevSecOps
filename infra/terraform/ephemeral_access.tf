# One-time access setup for the ephemeral EC2 test stage (see infra/ephemeral/).
# The CI role can launch and terminate tagged test instances, but it cannot create IAM
# roles: the instance role below is created here, once, and CI can only pass it on.

variable "ephemeral_instance_types" {
  description = "Instance types the CI role may launch (cost control)"
  type        = list(string)
  default     = ["t3.micro", "t3.small", "t3.medium"]
}

# ---------- role the test instance runs as ----------
data "aws_iam_policy_document" "ec2_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ephemeral_instance" {
  name               = "ephemeral-test-instance"
  assume_role_policy = data.aws_iam_policy_document.ec2_trust.json
}

# Lets the instance register with Systems Manager so the pipeline can run commands on it.
resource "aws_iam_role_policy_attachment" "ephemeral_ssm" {
  role       = aws_iam_role.ephemeral_instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "ephemeral_ecr_pull" {
  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # not resource-scopable
  }
  statement {
    sid = "PullFromOneRepo"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
    ]
    resources = [aws_ecr_repository.api.arn]
  }
}

resource "aws_iam_role_policy" "ephemeral_ecr_pull" {
  role   = aws_iam_role.ephemeral_instance.id
  policy = data.aws_iam_policy_document.ephemeral_ecr_pull.json
}

resource "aws_iam_instance_profile" "ephemeral_instance" {
  name = aws_iam_role.ephemeral_instance.name
  role = aws_iam_role.ephemeral_instance.name
}

# ---------- role GitHub Actions assumes to run the test stage ----------
resource "aws_iam_role" "github_ephemeral" {
  name                 = "github-actions-ephemeral-test"
  assume_role_policy   = data.aws_iam_policy_document.trust.json # same repo + main-branch trust as the push role
  max_session_duration = 3600
}

data "aws_iam_policy_document" "github_ephemeral" {
  #checkov:skip=CKV_AWS_356:Describe, SSM status and ec2 create actions cannot be scoped to a resource; they are read-only or limited by region/tag conditions below
  #checkov:skip=CKV_AWS_111:Write actions are limited by region, tag and instance-type conditions
  #checkov:skip=CKV_AWS_109:No IAM permissions are granted beyond PassRole of the single instance role

  statement {
    sid       = "ReadOnlyDescribe"
    actions   = ["ec2:Describe*"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestedRegion"
      values   = [var.region]
    }
  }

  statement {
    sid = "SsmStatusReads"
    actions = [
      "ssm:DescribeInstanceInformation",
      "ssm:GetCommandInvocation",
      "ssm:ListCommandInvocations",
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestedRegion"
      values   = [var.region]
    }
  }

  statement {
    sid       = "LaunchTaggedInstanceOfAllowedType"
    actions   = ["ec2:RunInstances"]
    resources = ["arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:instance/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Project"
      values   = ["secure-pipeline-demo"]
    }
    condition {
      test     = "StringEquals"
      variable = "ec2:InstanceType"
      values   = var.ephemeral_instance_types
    }
  }

  statement {
    sid     = "LaunchSupportingResources"
    actions = ["ec2:RunInstances"]
    resources = [
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:volume/*",
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:network-interface/*",
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:subnet/*",
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:security-group/*",
      "arn:aws:ec2:${var.region}::image/*",
    ]
  }

  statement {
    sid       = "CreateSecurityGroupInVpc"
    actions   = ["ec2:CreateSecurityGroup"]
    resources = ["arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:vpc/*"]
  }

  statement {
    sid       = "CreateTaggedSecurityGroup"
    actions   = ["ec2:CreateSecurityGroup"]
    resources = ["arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:security-group/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Project"
      values   = ["secure-pipeline-demo"]
    }
  }

  statement {
    sid     = "TagOnCreate"
    actions = ["ec2:CreateTags"]
    resources = [
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:instance/*",
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:volume/*",
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:network-interface/*",
      "arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:security-group/*",
    ]
    condition {
      test     = "StringEquals"
      variable = "ec2:CreateAction"
      values   = ["RunInstances", "CreateSecurityGroup"]
    }
  }

  statement {
    sid = "ManageOnlyTaggedSecurityGroups"
    actions = [
      "ec2:AuthorizeSecurityGroupEgress",
      "ec2:RevokeSecurityGroupEgress",
      "ec2:DeleteSecurityGroup",
    ]
    resources = ["arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:security-group/*"]
    condition {
      test     = "StringEquals"
      variable = "ec2:ResourceTag/Project"
      values   = ["secure-pipeline-demo"]
    }
  }

  statement {
    sid       = "TerminateOnlyTaggedInstances"
    actions   = ["ec2:TerminateInstances"]
    resources = ["arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:instance/*"]
    condition {
      test     = "StringEquals"
      variable = "ec2:ResourceTag/Project"
      values   = ["secure-pipeline-demo"]
    }
  }

  statement {
    sid       = "RunShellScriptDocument"
    actions   = ["ssm:SendCommand"]
    resources = ["arn:aws:ssm:${var.region}::document/AWS-RunShellScript"]
  }

  statement {
    sid       = "SendCommandToTaggedInstancesOnly"
    actions   = ["ssm:SendCommand"]
    resources = ["arn:aws:ec2:${var.region}:${data.aws_caller_identity.current.account_id}:instance/*"]
    condition {
      test     = "StringEquals"
      variable = "ssm:resourceTag/Project"
      values   = ["secure-pipeline-demo"]
    }
  }

  statement {
    sid       = "PassOnlyTheTestInstanceRole"
    actions   = ["iam:PassRole"]
    resources = [aws_iam_role.ephemeral_instance.arn]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "github_ephemeral" {
  role   = aws_iam_role.github_ephemeral.id
  policy = data.aws_iam_policy_document.github_ephemeral.json
}

output "ephemeral_role_arn" {
  description = "GitHub variable AWS_EPHEMERAL_ROLE_ARN"
  value       = aws_iam_role.github_ephemeral.arn
}

output "ephemeral_instance_profile" {
  description = "GitHub variable EPHEMERAL_INSTANCE_PROFILE"
  value       = aws_iam_instance_profile.ephemeral_instance.name
}
