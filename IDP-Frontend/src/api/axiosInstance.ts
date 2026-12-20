import axios from "axios";

export const axiosInstance = axios.create({
  baseURL: "http://localhost:8000",
  headers: {
    "Content-Type": "application/json",
  },
});
axiosInstance.interceptors.request.use(config => {
  config.headers.Authorization = "Bearer " + sessionStorage.getItem("token");
  config.headers["X-Team"] = sessionStorage.getItem("team") ?? "";
  return config;
});
