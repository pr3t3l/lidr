require "json"
require "net/http"

class AiServiceClient
  class Error < StandardError; end

  def initialize
    @base_url = ENV.fetch("AI_SERVICE_URL")
    @token = ENV.fetch("AI_SERVICE_TOKEN")
  end

  def estimate(payload)
    uri = URI("#{@base_url}/estimate/graph")
    request = Net::HTTP::Post.new(uri)
    request["Content-Type"] = "application/json"
    request["X-Service-Token"] = @token
    request.body = JSON.generate(payload)

    response = Net::HTTP.start(
      uri.host,
      uri.port,
      open_timeout: 5,
      read_timeout: 180
    ) { |http| http.request(request) }

    body = JSON.parse(response.body)
    return body if response.is_a?(Net::HTTPSuccess)

    raise Error, "AI service returned #{response.code}: #{body}"
  rescue JSON::ParserError, IOError, SystemCallError, Timeout::Error => e
    raise Error, "AI service request failed: #{e.message}"
  end
end
