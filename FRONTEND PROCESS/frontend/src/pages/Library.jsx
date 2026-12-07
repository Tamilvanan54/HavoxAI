import { useState, useEffect } from "react";
import axios from "axios";
import { API_BASE_URL } from "../config/api";

const STANDARDS = [
  "1st Standard",
  "2nd Standard",
  "3rd Standard",
  "4th Standard",
  "5th Standard",
  "6th Standard",
  "7th Standard",
  "8th Standard",
  "9th Standard",
  "10th Standard",
  "11th Standard",
  "12th Standard",
];

const SECTIONS = ["A", "B", "C", "D"];

export default function Library() {
  const role = (localStorage.getItem("role") || "").toLowerCase().trim();
  const userStandard = localStorage.getItem("standard") || localStorage.getItem("department") || "";
  const userSection = localStorage.getItem("section") || localStorage.getItem("year") || "";
  const userSchool = localStorage.getItem("school_name") || localStorage.getItem("college") || "";
  const userEmail = localStorage.getItem("email") || "";

  const isStudent = role === "student";
  const isStaffOrAdmin = role === "admin" || role === "staff";

  const [file, setFile] = useState(null);
  const [pdfs, setPdfs] = useState([]);
  const [pdfDetails, setPdfDetails] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [uploadStandard, setUploadStandard] = useState("10th Standard");
  const [uploadSection, setUploadSection] = useState("ALL");

  useEffect(() => {
    fetchPDFs();
  }, []);

  const fetchPDFs = async () => {
    try {
      const params = {};
      if (userSchool) {
        params.school_name = userSchool;
      }
      if (isStudent) {
        params.standard = userStandard;
        params.section = userSection;
        params.role = "student";
      }

      const response = await axios.get(`${API_BASE_URL}/pdfs`, { params });

      if (response.data && response.data.details) {
        setPdfDetails(response.data.details);
        setPdfs(response.data.files);
      } else {
        setPdfs(response.data.files || []);
        setPdfDetails((response.data.files || []).map((f) => ({ filename: f, standard: "ALL", section: "ALL" })));
      }
    } catch (error) {
      console.error("Fetch PDFs Error:", error);
    }
  };

  const uploadPDF = async () => {
    if (!file) {
      alert("Please select a PDF file first!");
      return;
    }

    const formData = new FormData();
    formData.append("pdf", file);
    formData.append("school_name", userSchool || "ALL");
    formData.append("standard", uploadStandard);
    formData.append("section", uploadSection);
    formData.append("uploaded_by", userEmail);

    try {
      setUploading(true);
      const response = await axios.post(`${API_BASE_URL}/upload-pdf`, formData, {
        headers: { "Content-Type": "multipart/form-data" }
      });

      if (response.data && response.data.status === false) {
        alert(response.data.message || "Failed to upload PDF.");
      } else {
        await fetchPDFs();
        setFile(null);
        alert(`PDF Uploaded & processed for ${uploadStandard} - Section ${uploadSection}!`);
      }
    } catch (error) {
      console.error("PDF UPLOAD ERROR:", error);
      alert("Failed to upload PDF. Please check server connection.");
    } finally {
      setUploading(false);
    }
  };

  const deletePDF = async (filename) => {
    const confirmDelete = window.confirm(`Delete ${filename}?`);
    if (!confirmDelete) return;

    try {
      await axios.delete(`${API_BASE_URL}/delete-pdf`, {
        params: { filename }
      });
      fetchPDFs();
    } catch (error) {
      console.error("Delete PDF Error:", error);
    }
  };

  return (
    <div
      style={{
        minHeight: "100vh",
        background: "#171717",
        color: "white",
        padding: "30px",
        boxSizing: "border-box"
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "25px" }}>
        <div>
          <h1 style={{ color: "#3b82f6", margin: "0 0 6px 0", fontSize: "28px" }}>
            📚 PDF Library
          </h1>
          {isStudent && (
            <p style={{ margin: 0, color: "#9ca3af", fontSize: "14px" }}>
              Showing study materials for{" "}
              <strong style={{ color: "#38bdf8" }}>
                {userStandard || "All Standards"}
                {userSection ? ` — Section ${userSection}` : ""}
              </strong>
            </p>
          )}
        </div>
      </div>

      {/* STAFF / ADMIN UPLOAD SECTION */}
      {isStaffOrAdmin && (
        <div
          style={{
            background: "#262626",
            padding: "20px",
            borderRadius: "15px",
            border: "1px solid #333",
            marginBottom: "25px"
          }}
        >
          <h3 style={{ margin: "0 0 15px 0", fontSize: "16px", color: "#38bdf8" }}>
            📤 Upload Study Material Document
          </h3>

          <div style={{ display: "flex", gap: "15px", flexWrap: "wrap", alignItems: "center", marginBottom: "15px" }}>
            <div>
              <label style={{ fontSize: "12px", color: "#9ca3af", display: "block", marginBottom: "4px" }}>
                Select Standard
              </label>
              <select
                value={uploadStandard}
                onChange={(e) => setUploadStandard(e.target.value)}
                style={{
                  padding: "10px 14px",
                  background: "#171717",
                  color: "white",
                  border: "1px solid #404040",
                  borderRadius: "8px"
                }}
              >
                {STANDARDS.map((std) => (
                  <option key={std} value={std}>{std}</option>
                ))}
                <option value="ALL">All Standards</option>
              </select>
            </div>

            <div>
              <label style={{ fontSize: "12px", color: "#9ca3af", display: "block", marginBottom: "4px" }}>
                Select Section
              </label>
              <select
                value={uploadSection}
                onChange={(e) => setUploadSection(e.target.value)}
                style={{
                  padding: "10px 14px",
                  background: "#171717",
                  color: "white",
                  border: "1px solid #404040",
                  borderRadius: "8px"
                }}
              >
                {SECTIONS.map((sec) => (
                  <option key={sec} value={sec}>Section {sec}</option>
                ))}
                <option value="ALL">All Sections</option>
              </select>
            </div>

            <div style={{ flex: 1, minWidth: "220px" }}>
              <label style={{ fontSize: "12px", color: "#9ca3af", display: "block", marginBottom: "4px" }}>
                Select PDF File
              </label>
              <input
                type="file"
                accept=".pdf"
                onChange={(e) => setFile(e.target.files[0])}
                style={{ color: "white" }}
              />
            </div>

            <div style={{ marginTop: "18px" }}>
              <button
                onClick={uploadPDF}
                disabled={uploading}
                style={{
                  background: uploading ? "#6b7280" : "#2563eb",
                  color: "white",
                  border: "none",
                  padding: "11px 24px",
                  borderRadius: "8px",
                  fontWeight: "600",
                  cursor: uploading ? "not-allowed" : "pointer"
                }}
              >
                {uploading ? "Uploading & Processing..." : "Upload Document"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* DOCUMENT LIST */}
      <div
        style={{
          background: "#262626",
          borderRadius: "15px",
          padding: "20px",
          border: "1px solid #333"
        }}
      >
        <h2 style={{ color: "#3b82f6", marginBottom: "20px", fontSize: "18px" }}>
          Uploaded Study Materials
        </h2>

        {pdfDetails.length > 0 ? (
          pdfDetails.map((item, index) => {
            const stdVal = item.standard || item.department || "ALL";
            const secVal = item.section || item.year || "ALL";
            return (
              <div
                key={index}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  background: "#171717",
                  border: "1px solid #333",
                  padding: "16px",
                  borderRadius: "12px",
                  marginBottom: "12px"
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: "14px" }}>
                  <span style={{ fontSize: "24px" }}>📄</span>
                  <div>
                    <div style={{ fontWeight: "600", fontSize: "15px", color: "white" }}>
                      {item.filename}
                    </div>
                    <div style={{ display: "flex", gap: "8px", marginTop: "6px" }}>
                      <span
                        style={{
                          background: "#1e3a8a",
                          color: "#93c5fd",
                          padding: "2px 8px",
                          borderRadius: "6px",
                          fontSize: "11px",
                          fontWeight: "500"
                        }}
                      >
                        {stdVal}
                      </span>
                      {secVal && secVal !== "ALL" && (
                        <span
                          style={{
                            background: "#065f46",
                            color: "#6ee7b7",
                            padding: "2px 8px",
                            borderRadius: "6px",
                            fontSize: "11px",
                            fontWeight: "500"
                          }}
                        >
                          Section {secVal}
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                <div style={{ display: "flex", gap: "10px", alignItems: "center" }}>
                  <button
                    onClick={() => window.open(`${API_BASE_URL}/view-pdf/${item.filename}`, "_blank")}
                    style={{
                      background: "#2563eb",
                      color: "white",
                      border: "none",
                      padding: "8px 16px",
                      borderRadius: "8px",
                      cursor: "pointer",
                      fontWeight: "500",
                      fontSize: "13px"
                    }}
                  >
                    View PDF
                  </button>

                  {isStaffOrAdmin && (
                    <button
                      onClick={() => deletePDF(item.filename)}
                      style={{
                        background: "#dc2626",
                        color: "white",
                        border: "none",
                        padding: "8px 16px",
                        borderRadius: "8px",
                        cursor: "pointer",
                        fontWeight: "500",
                        fontSize: "13px"
                      }}
                    >
                      Delete
                    </button>
                  )}
                </div>
              </div>
            );
          })
        ) : (
          <div style={{ textAlign: "center", padding: "30px", color: "#9ca3af" }}>
            No study material documents available for this selection.
          </div>
        )}
      </div>
    </div>
  );
}
