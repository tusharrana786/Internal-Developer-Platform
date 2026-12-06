import { axiosInstance } from "./axiosInstance";

type CreatedService = {
  id: number;
  name: string;
  runtime: "fastapi";
  context: string;
  namespace: string;
  deployment_name: string;
  service_name: string;
  image: string;
};

export const createService = async (payload: { name: string; runtime: string }) => {
  const { data } = await axiosInstance.post<CreatedService>("/services", payload);
  return data;
};

export const generateService = async (payload: { name: string; runtime: string }) => {
  const { data } = await axiosInstance.post("/services/generate", payload);
  return data;
};

export const downloadServiceZip = async (serviceName: string) => {
  const response = await axiosInstance.get(`/services/download/${serviceName}`, {
    responseType: "blob",
  });

  const url = window.URL.createObjectURL(
    new Blob([response.data], { type: "application/zip" })
  );
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", `${serviceName}.zip`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(url);
};
