class EstimationsController < ApplicationController
  def create
    payload = params.permit(:transcript, :estimation_id).to_h
    raise ActionController::ParameterMissing, :transcript if payload["transcript"].blank?

    render json: AiServiceClient.new.estimate(payload)
  rescue AiServiceClient::Error => e
    render json: { status: "upstream_error", detail: e.message }, status: :bad_gateway
  end
end
