# CloudWatch alarms on the EMF metrics the app emits to stdout.
# Prerequisite: container logs must reach CloudWatch Logs (ECS awslogs driver,
# or Fluent Bit / CloudWatch agent on EKS). EMF lines are parsed automatically.

variable "alarm_email" { type = string }
variable "service_name" {
  type    = string
  default = "secure-api"
}
variable "metric_namespace" {
  type    = string
  default = "DevSecOpsDemo"
}

resource "aws_sns_topic" "alerts" {
  name              = "${var.service_name}-alerts"
  kms_master_key_id = "alias/aws/sns"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

resource "aws_cloudwatch_metric_alarm" "errors_5xx" {
  alarm_name          = "${var.service_name}-5xx"
  alarm_description   = "More than 5 server errors per minute for 5 minutes"
  namespace           = var.metric_namespace
  metric_name         = "RequestCount"
  dimensions          = { Service = var.service_name, StatusClass = "5xx" }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 5
  threshold           = 5
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "latency_p95" {
  alarm_name          = "${var.service_name}-latency-p95"
  alarm_description   = "p95 latency above 500 ms for 10 minutes"
  namespace           = var.metric_namespace
  metric_name         = "Latency"
  dimensions          = { Service = var.service_name }
  extended_statistic  = "p95"
  period              = 60
  evaluation_periods  = 10
  threshold           = 500
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "failed_logins" {
  alarm_name          = "${var.service_name}-failed-logins"
  alarm_description   = "Sustained failed logins - possible credential stuffing"
  namespace           = var.metric_namespace
  metric_name         = "LoginAttempts"
  dimensions          = { Service = var.service_name, Result = "bad_credentials" }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 5
  threshold           = 30
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}
