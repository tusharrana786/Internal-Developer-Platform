import { useMutation } from "@tanstack/react-query";
import { createService } from "../api/services";

export const useCreateService = () => {
  return useMutation({
    mutationFn: createService,
  });
};