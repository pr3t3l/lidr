Rails.application.routes.draw do
  root "home#show"
  get "/health", to: "health#show"
  post "/estimations", to: "estimations#create"
end
