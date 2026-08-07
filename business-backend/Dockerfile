FROM ruby:3.3-slim

ENV RAILS_ENV=production \
    BUNDLE_WITHOUT="development:test" \
    BUNDLE_PATH=/usr/local/bundle

RUN apt-get update -qq && \
    apt-get install -y --no-install-recommends build-essential libpq-dev && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY Gemfile ./
RUN bundle install --jobs 4 --retry 3

COPY . .

RUN chmod +x bin/rails entrypoint.sh

EXPOSE 3000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD ruby -rnet/http -e "r=Net::HTTP.get_response(URI('http://localhost:3000/health')); exit(r.is_a?(Net::HTTPSuccess) ? 0 : 1)" || exit 1

ENTRYPOINT ["./entrypoint.sh"]
CMD ["bundle", "exec", "ruby", "bin/rails", "server", "-b", "0.0.0.0", "-p", "3000"]
