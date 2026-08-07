class HealthController < ApplicationController
  def show
    ActiveRecord::Base.connection.select_value("SELECT 1")
    render json: { status: "ok", database: "connected" }
  rescue ActiveRecord::ActiveRecordError => e
    render json: { status: "error", detail: e.message }, status: :service_unavailable
  end
end
