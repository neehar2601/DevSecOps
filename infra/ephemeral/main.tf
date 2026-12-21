# Short-lived EC2 instance used to test the published image in a real AWS environment.
# Created and destroyed by .github/workflows/ephemeral-test.yml inside a single job.
# No SSH, no key pair and no inbound rules: the pipeline talks to it through SSM.

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]
  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }
  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
}

resource "aws_security_group" "test" {
  name        = "ephemeral-test-${var.run_id}"
  description = "Ephemeral test instance: no inbound, HTTPS out only"
  vpc_id      = data.aws_vpc.default.id

  # Outbound HTTPS only: SSM, ECR, OS packages and the Postgres image pull.
  egress {
    description = "HTTPS to AWS services and registries"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "ephemeral-test-${var.run_id}"
  }
}

resource "aws_instance" "test" {
  #checkov:skip=CKV_AWS_88:Public IP is only for outbound access to ECR and SSM. The security group has no inbound rules.
  #checkov:skip=CKV_AWS_126:Detailed monitoring is pointless for a 10-minute throwaway instance, and enabling it needs an extra IAM permission (ec2:MonitorInstances)
  ami                         = data.aws_ami.al2023.id
  instance_type               = var.instance_type
  subnet_id                   = data.aws_subnets.default.ids[0]
  vpc_security_group_ids      = [aws_security_group.test.id]
  iam_instance_profile        = var.instance_profile_name
  associate_public_ip_address = true
  ebs_optimized               = true
  monitoring                  = false

  # IMDSv2 only; hop limit 1 stops containers on the host from reaching the metadata service.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    encrypted             = true
    volume_type           = "gp3"
    volume_size           = 20
    delete_on_termination = true
  }

  user_data_replace_on_change = true
  user_data                   = <<-EOT
    #!/bin/bash
    set -euxo pipefail
    dnf install -y docker jq
    systemctl enable --now docker
  EOT

  tags = {
    Name = "ephemeral-test-${var.run_id}"
  }
}
